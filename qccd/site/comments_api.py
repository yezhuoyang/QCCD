#!/usr/bin/env python3
"""Accounts, comments and discussions for qccd.academy: one file, standard library only.

    python3 comments_api.py serve   --db comments.db --port 8200 --admins a@b.c[,d@e.f]
                                    [--host 127.0.0.1] [--secure] [--proxied] [mail options]
                                    [--discuss members|anyone] [--discuss-notify] [--discuss-store-mb N]
    python3 comments_api.py passwd  --db comments.db EMAIL [--name NAME] [--password PW]
    python3 comments_api.py invite  --db comments.db EMAIL [--name NAME] [--note ...] [--send]
    python3 comments_api.py access  --db comments.db EMAIL (--allow | --revoke)
    python3 comments_api.py users   --db comments.db
    python3 comments_api.py invites --db comments.db
    python3 comments_api.py threads --db comments.db
    python3 comments_api.py discussions --db comments.db [--delete ID]

The website is static files; this is the one process behind it, reached through nginx at
`/api/`.  It keeps users (email, display name, scrypt password hash, a colour), sessions
(a random token in an HttpOnly cookie, hashed at rest), and comment threads: a thread is
pinned to one page at one anchor (the element and the fraction of it the reader clicked,
as JSON the browser wrote), and holds one or more comments.  Only a signed-in reader sees
any of it; a reader deletes their own comments; an admin (`--admins`) deletes anything.

Comments are also counted.  `credits` is an append-only ledger with one row per comment,
written when it is posted and marked rather than removed when the comment is deleted, so a
comment that has been dealt with and taken off the page still counts for whoever noticed the
thing.  `/api/credit` is what the Credit page reads.

The site is by invitation.  Nobody registers unasked: an admin names an email, the server
mails that address a one-time link carrying a token it keeps only as a hash, and following
the link is the only way to make an account -- with the address the admin named, which the
person registering cannot change.  An invitation expires (INVITE_DAYS), is spent the moment
it makes an account, and can be withdrawn before then.  An account itself closes the same
way: `access` 0 refuses the sign-in and drops the sessions it already had, so removing
somebody does not wait for their cookie to run out.  Admins are always let in.

Copy this file anywhere on the server and run it under systemd as an unprivileged user;
it imports nothing outside the standard library and needs no install.

    GET    /api/health
    GET    /api/me                          -> {"user": {...} | null}   (a user says its `perms`)
    GET    /api/authz?need=member|<perm>    -> 200, 401 (nobody signed in) or 403 (signed in, not
                                               granted): what nginx asks before it serves a page
                                               that is not for every visitor (`auth_request`)
    GET    /api/invite?token=...            -> {"invite": {email, name, expires}}  (public)
    POST   /api/register  {token, password, name}
    POST   /api/login     {email, password}
    POST   /api/logout
    POST   /api/password  {old, new}
    GET    /api/credit                      -> {"people": [...], "items": [...]}  (signed in)
    GET    /api/threads?page=/physics/      -> {"threads": [...]}          (signed in)
    POST   /api/threads   {page, anchor, text}                           (signed in)
    POST   /api/threads/<id>/comments  {text}                            (signed in)
    POST   /api/threads/<id>/resolve  {resolved}   (signed in: mark it addressed, or reopen)
    DELETE /api/threads/<id>                       (the thread's author, or an admin)
    DELETE /api/comments/<id>                      (the comment's author, or an admin)
    GET    /api/admin/people                       (admin: every account and invitation)
    GET    /api/admin/threads                      (admin: every thread, newest first)
    POST   /api/admin/invites  {email, name, note, send}   (admin: invite, mail the link)
    DELETE /api/admin/invites/<id>                 (admin: withdraw an unused invitation)
    POST   /api/admin/users/<id>/access  {allow}   (admin: let an account in, or close it)
    POST   /api/leaderboard/grant  {purpose, code}  (signed in: a 5-minute grant for the official leaderboard)
    GET    /api/progress                    -> {"user": {...} | null, "progress": {...} | null}
    POST   /api/progress  {stars: {A1: 1, B2: 2, ...}}   (signed in: record what the course awarded)

The course keeps a reader's stars per lesson in their browser (localStorage).  A signed-in
reader's stars are also kept here, so their progress follows the account rather than the
browser: `progress` has one row per (reader, lesson) with the most stars ever recorded for
it, when the lesson was first done, and when it last went up.  A record only ever raises a
count, so a stale browser can never take a star away.  The GET answers 200 when nobody is
signed in, because the Learn page asks on every visit and a 401 would be a console error.

The official leaderboard (a separate service, /official/) credits each submission to a person.
A workspace signs in there with a code the person approves on /connect/; this service vouches
for who approved it with a GRANT: {account id, name, purpose, code, expiry} signed with
HMAC-SHA256 under QCCD_ACCOUNT_SECRET, which only this service and the official one hold (the
unit reads it from EnvironmentFile=-/etc/qccd/account.env).  purpose "link" approves one
sign-in code; "manage" lists or revokes the person's own keys; "tasks" claims a Goal 3 shard
or submits its result from the browser (docs/goal3-tasks.md), with no code.  Without the secret
the route answers 503, and nothing else here changes.

DISCUSSIONS (the Discuss page, qccd/site/discuss.py) are the one part of this service a visitor
reads: a discussion is a title, a category and a body in Markdown, with replies under it, and
anybody may read all of it without an account.  Who may WRITE is the server's `--discuss`:
`members` (the default: a signed-in account) or `anyone` (a visitor too, under a name they
give).  A visitor's post is theirs through a KEY the server hands back once and keeps only as a
hash: the browser that wrote the post keeps the key and can edit or delete it; nobody else can
but an admin.  The body is stored as written and never rendered here: the page renders it, and
builds every element itself, so nothing a writer types becomes markup.

A post may carry FILES: a figure (PNG, JPEG, GIF or WebP, told by its first bytes, not by what
the request claims) or a DESIGN (a `qccd.studio` snapshot, the file the Studio saves, which the
page plays in the Studio's own embed mode).  A file is stored in the database under a random
id, served back with the type its bytes have, `nosniff` and a sandboxing policy, and never
executed; SVG is refused because it can carry script.  Writing is rate-limited per address,
more tightly for a visitor, and all files together are capped (`--discuss-store-mb`).

    GET    /api/discuss[?category=&q=&offset=]  -> {"discussions": [...], "categories": [...], "policy": {...}}
    GET    /api/discuss/<id>                    -> {"discussion": {..., "body", "replies": [...]}}
    POST   /api/discuss  {category, title, body[, name]}          -> {"discussion", "key"?}
    POST   /api/discuss/<id>/replies  {body[, name]}              -> {"reply", "key"?}
    POST   /api/discuss/<id>/edit  {title?, body?, category?[, key]}
    POST   /api/discuss/replies/<id>/edit  {body[, key]}
    DELETE /api/discuss/<id>  {[key]}          (its author, or an admin)
    DELETE /api/discuss/replies/<id>  {[key]}  (its author, or an admin)
    POST   /api/discuss/<id>/state  {pinned?, closed?}   (an admin; its author may close or reopen)
    POST   /api/discuss/upload?kind=image|design&name=...   the file as the request's body -> {"file": {...}}
    GET    /api/discuss/file/<id>               the file

Errors are `{"error": "..."}` with the status that names them: 400 malformed, 401 not
signed in, 403 not allowed (also a cross-site Origin, and a closed account), 404, 409 the
email is taken or the invitation is spent, 410 the invitation expired, 413 too large,
429 too many sign-in attempts.  Responses are never cached.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import http.cookies
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl as ssl_mod
import sys
import threading
import time
from collections import deque
from email.message import EmailMessage
from email.utils import formataddr
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

SESSION_DAYS = 30
INVITE_DAYS = 14
COOKIE = "qccd_session"
MAX_BODY = 64 * 1024
MAX_TEXT = 4000
MAX_ANCHOR = 4000
MAX_PAGE = 300
MAX_NAME = 60
MAX_NOTE = 500
MIN_PASSWORD = 8
N_COLOURS = 12
ATTEMPTS, ATTEMPT_WINDOW = 30, 15 * 60          # sign-in, registration, invite lookups per IP
DEFAULT_SITE = "https://qccd.academy"
GRANT_TTL = 300                                  # seconds a leaderboard grant is good for
EMAIL_RE = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
# A1, B8, R9, C4, D4: the course's lesson ids; or a namespaced id, "book:V2.1.ex4" (the book's
# exercises), which the course's own sync never reads back (it keeps only bare course ids)
LESSON_RE = re.compile(r"^(?:[A-Z][0-9]{1,2}|[a-z]+:[A-Za-z0-9._-]{1,48})$")
COURSE_RE = re.compile(r"^[A-Z][0-9]{1,2}$")
MAX_LESSONS = 100
MAX_STARS = 3                                    # done, the boundary, the challenge

# ---- discussions
MAX_TITLE = 140
MAX_POST = 20000                                 # characters of Markdown in a discussion or a reply
MAX_POST_BODY = 128 * 1024                       # bytes of a request that carries one
MAX_IMAGE = 2 * 1024 * 1024                      # bytes of a figure
MAX_DESIGN = 512 * 1024                          # bytes of a Studio snapshot
MAX_FILENAME = 80
STORE_MB = 300                                   # all files together (`--discuss-store-mb`)
#: a file no post names is dropped once it is this old (seconds): long enough for a post to be
#: written around it, a draft kept for days included
FILE_GRACE = 14 * 86400
FILE_ID_RE = re.compile(r"(?<![0-9a-f])[0-9a-f]{20}(?![0-9a-f])")
PAGE_SIZE = 60                                   # discussions a list request answers with
#: writes per address in a window: (visitor, member).  A visitor's are few: nothing else stands
#: between an open form and a script.
POST_RATE = {"window": 10 * 60, "guest": 5, "member": 40}
POST_DAY = {"window": 24 * 3600, "guest": 25, "member": 400}
UPLOAD_RATE = {"window": 3600, "guest": 12, "member": 120}
#: what a discussion is filed under: key -> (title, what belongs there).  The page lists them in
#: this order, and `new=<key>` in its address opens the form on one.
DISCUSS_CATEGORIES = {
    "questions": ("Questions", "Anything about trapped ions, the machines here, or how to use the site."),
    "architecture": ("Architecture and designs", "A floorplan, a machine or a programme: show a design that plays "
                                                 "in the post, and ask how it should be judged."),
    "rules": ("Rules", "Proposals to add, drop or reword a rule. Cite the rule; the change itself is a pull request "
                       "that touches the rule's prose, its two implementations and the parity test together."),
    "bugs": ("Bugs", "Something the Studio, the compiler or the checker got wrong. Attach the design the Studio "
                     "saves; a reproducible one becomes an issue."),
    "features": ("Features", "What the platform should do next."),
}
#: a figure is what its first bytes say it is
IMAGE_MAGIC = ((b"\x89PNG\r\n\x1a\n", "image/png", "png"), (b"\xff\xd8\xff", "image/jpeg", "jpg"),
               (b"GIF87a", "image/gif", "gif"), (b"GIF89a", "image/gif", "gif"))

#: the permissions an account can be granted, and what each opens (the website's nginx
#: snippet, qccd/site/deploy/nginx-access.conf, names the same words)
PERMS = {
    "layers": "the programmes compiled onto machines built in layers, and their numbers: /layers/",
    "hamsim": "the unpublished co-designs of Fault-tolerant Hamiltonian Simulation, and the index that "
              "lists them: /hamsim/m/",
}
#: where a permission leads.  The bar of every page is public text, so it does not name a
#: guarded page: a granted reader's bar is told its links here, with who they are (`/api/me`).
#: A permission whose pages are reached from a page of the bar (`hamsim`: the section's index, in
#: the form the web server picks for the reader) needs no link of its own.
PERM_LINKS = {
    "layers": {"title": "Layers", "href": "/layers/", "note": "machines built in layers, to turn in 3D"},
}
#: more links of a permission, kept on the server and not in this file, which is public: QCCD_PERM_LINKS is
#: the path of a JSON object {permission: [link, ...]}, its links written as MEMBER_LINKS writes them.  A
#: link is told only to a holder of the permission, and only if it lies under the permission's own place
#: (`PERM_LINKS`), so the file can name a page there and nothing else.
LINK_KEYS = ("title", "href", "note", "part", "menu", "bar")


def more_links(perms, path: str | None = None) -> list[dict]:
    """The server's own links for `perms` (QCCD_PERM_LINKS); none where the file is missing or not JSON."""
    path = path or os.environ.get("QCCD_PERM_LINKS")
    if not path:
        return []
    try:
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
    except (OSError, ValueError):
        return []
    out = []
    for p in perms:
        under = PERM_LINKS.get(p, {}).get("href")
        for link in (doc.get(p) or []) if under and isinstance(doc, dict) else []:
            if (isinstance(link, dict) and isinstance(link.get("title"), str) and isinstance(link.get("href"), str)
                    and link["href"].startswith(under) and ".." not in link["href"]):
                out.append({k: str(link[k]) for k in LINK_KEYS if k in link})
    return out


#: where being signed in leads: the places for members (`qccd/site/access.py`), which the bar leaves out
#: for the same reason.  `menu` names the menu of the bar the link joins, by the `data-part` of the menu's
#: head (QEC is a line of the Research menu).  On a page whose bar has no such menu, `bar` names the place
#: of the bar the link is put before, as a place of its own; a link with neither joins the Learn menu.
MEMBER_LINKS = [
    {"title": "QEC", "href": "/board/", "part": "board", "menu": "research", "bar": "reproduce",
     "note": "QEC memories and logical operations, co-designed with the machine: the studies and their boards"},
    # a place of its own in the bar, before People: in the Learn menu nobody found it (the user, 2026-12-14)
    {"title": "Update History", "href": "/history/", "part": "history", "bar": "people",
     "note": "every change to the project: what, why, when and who"},
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL, pw TEXT NOT NULL,
  color INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS invites(
  id INTEGER PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT NOT NULL DEFAULT '',
  token_hash TEXT NOT NULL UNIQUE, note TEXT NOT NULL DEFAULT '',
  invited_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
  created REAL NOT NULL, expires REAL NOT NULL, sent REAL, accepted REAL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
  created REAL NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS threads(
  id INTEGER PRIMARY KEY, page TEXT NOT NULL, anchor TEXT NOT NULL,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS comments(
  id INTEGER PRIMARY KEY, thread_id INTEGER NOT NULL REFERENCES threads(id) ON DELETE CASCADE,
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, text TEXT NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS credits(
  id INTEGER PRIMARY KEY, comment_id INTEGER NOT NULL UNIQUE, thread_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL, name TEXT NOT NULL, page TEXT NOT NULL, text TEXT NOT NULL,
  created REAL NOT NULL, removed REAL);
CREATE TABLE IF NOT EXISTS progress(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, lesson TEXT NOT NULL,
  stars INTEGER NOT NULL, first_done REAL NOT NULL, updated REAL NOT NULL,
  PRIMARY KEY(user_id, lesson));
CREATE TABLE IF NOT EXISTS grants(
  user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE, perm TEXT NOT NULL,
  created REAL NOT NULL, PRIMARY KEY(user_id, perm));
CREATE TABLE IF NOT EXISTS discussions(
  id INTEGER PRIMARY KEY, category TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL,
  user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, guest TEXT NOT NULL DEFAULT '',
  key_hash TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, edited REAL, active REAL NOT NULL,
  pinned INTEGER NOT NULL DEFAULT 0, closed REAL);
CREATE TABLE IF NOT EXISTS replies(
  id INTEGER PRIMARY KEY, discussion_id INTEGER NOT NULL REFERENCES discussions(id) ON DELETE CASCADE,
  body TEXT NOT NULL, user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
  guest TEXT NOT NULL DEFAULT '', key_hash TEXT NOT NULL DEFAULT '', ip TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL, edited REAL);
CREATE TABLE IF NOT EXISTS files(
  id TEXT PRIMARY KEY, kind TEXT NOT NULL, mime TEXT NOT NULL, name TEXT NOT NULL, size INTEGER NOT NULL,
  data BLOB NOT NULL, user_id INTEGER REFERENCES users(id) ON DELETE SET NULL, ip TEXT NOT NULL DEFAULT '',
  created REAL NOT NULL);
CREATE INDEX IF NOT EXISTS discussions_active ON discussions(pinned, active);
CREATE INDEX IF NOT EXISTS replies_discussion ON replies(discussion_id);
CREATE INDEX IF NOT EXISTS threads_page ON threads(page);
CREATE INDEX IF NOT EXISTS credits_user ON credits(user_id);
CREATE INDEX IF NOT EXISTS comments_thread ON comments(thread_id);
CREATE INDEX IF NOT EXISTS sessions_user ON sessions(user_id);
CREATE INDEX IF NOT EXISTS invites_token ON invites(token_hash);
"""


# ------------------------------------------------------------------------- leaderboard grants

def _b64u(b: bytes) -> str:
    import base64
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode("ascii")


def sign_grant(secret: str, user, purpose: str, code, now: float | None = None) -> str:
    """What the official service's `verify_grant` (qccd/official/accounts.py) accepts: the payload,
    base64url, a dot, and its HMAC-SHA256 under the shared secret."""
    now = time.time() if now is None else now
    payload = {"v": 1, "aud": "qccd-official", "sub": str(user["id"]), "name": user["name"], "purpose": purpose,
               "code": code, "iat": now, "exp": now + GRANT_TTL, "jti": secrets.token_hex(8)}
    body = _b64u(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    return body + "." + _b64u(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())


# ------------------------------------------------------------------------- passwords

def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode("utf-8"), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt$16384$8$1${salt.hex()}${h.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        kind, n, r, p, salt, h = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(pw.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p), dklen=32)
        return hmac.compare_digest(got.hex(), h)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


# ------------------------------------------------------------------------- the store

class Store:
    """SQLite behind one lock for writes; every call opens its own connection, so the
    threaded server never shares one across threads."""

    def __init__(self, path: str, admins: set[str]):
        self.path = path
        self.admins = {a.strip().lower() for a in admins if a.strip()}
        self.lock = threading.Lock()
        with self.connect() as c:
            c.executescript(SCHEMA)
            # a database written before invitations existed: everybody already in it keeps
            # their account, and is closed one at a time from the panel or `access`.
            if "access" not in {r["name"] for r in c.execute("PRAGMA table_info(users)")}:
                c.execute("ALTER TABLE users ADD COLUMN access INTEGER NOT NULL DEFAULT 1")
            # a note can be marked ADDRESSED instead of deleted: the reader who wrote it
            # asked how to say "this one is done" without losing what was said.  Null is
            # open, which is what every thread written before this was.
            tcols = {r["name"] for r in c.execute("PRAGMA table_info(threads)")}
            if "resolved" not in tcols:
                c.execute("ALTER TABLE threads ADD COLUMN resolved REAL")
                c.execute("ALTER TABLE threads ADD COLUMN resolved_by INTEGER")
            # every comment that exists earns its credit, including the ones posted before
            # this ledger did.  `OR IGNORE` on the unique comment_id makes it idempotent, so
            # it also catches anything written while an older copy of this file was running.
            c.execute("INSERT OR IGNORE INTO credits(comment_id,thread_id,user_id,name,page,text,created) "
                      "SELECT cm.id, cm.thread_id, cm.user_id, u.name, t.page, cm.text, cm.created "
                      "FROM comments cm JOIN threads t ON t.id=cm.thread_id JOIN users u ON u.id=cm.user_id")

    def connect(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA journal_mode=WAL")
        c.execute("PRAGMA foreign_keys=ON")
        return c

    # -- users
    def user_json(self, row, me: bool = False) -> dict:
        d = {"id": row["id"], "name": row["name"], "color": row["color"]}
        if me:
            d["email"] = row["email"]
            d["admin"] = row["email"].lower() in self.admins
            d["access"] = self.may_sign_in(row)
            d["perms"] = self.perms_of(row["id"])
            d["links"] = (MEMBER_LINKS + [PERM_LINKS[p] for p in d["perms"] if p in PERM_LINKS]
                          + more_links(d["perms"]))
        return d

    # -- what an account may see beyond what every signed-in reader may
    #
    # Three kinds of reader: a VISITOR (nobody signed in), a MEMBER (any open account: the
    # site is by invitation), and a member who was GRANTED a named permission.  A permission
    # is a word (`PERMS`); it is given to an account by hand, one account at a time, and being
    # an admin gives none: who sees unpublished results is a list of people, not a role.
    def perms_of(self, user_id: int) -> list[str]:
        with self.connect() as c:
            return [r["perm"] for r in c.execute("SELECT perm FROM grants WHERE user_id=? ORDER BY perm",
                                                 (user_id,))]

    def set_grant(self, email: str, perm: str, allow: bool) -> dict:
        if perm not in PERMS:
            raise HttpError(400, f"no such permission: {perm} (there is: {', '.join(sorted(PERMS))})")
        with self.lock, self.connect() as c:
            row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if row is None:
                raise HttpError(404, f"no account for {email}")
            if allow:
                c.execute("INSERT OR IGNORE INTO grants(user_id,perm,created) VALUES(?,?,?)",
                          (row["id"], perm, time.time()))
            else:
                c.execute("DELETE FROM grants WHERE user_id=? AND perm=?", (row["id"], perm))
        return {"email": row["email"], "name": row["name"], "perms": self.perms_of(row["id"])}

    def grants(self) -> list[dict]:
        with self.connect() as c:
            return [dict(r) for r in c.execute(
                "SELECT g.perm, u.email, u.name FROM grants g JOIN users u ON u.id=g.user_id "
                "ORDER BY g.perm, u.id")]

    def may_sign_in(self, row) -> bool:
        """An account is let in while it is open; an admin always is."""
        return bool(row["access"]) or row["email"].lower() in self.admins

    def set_access(self, user_id: int, allow: bool) -> dict:
        """Opens or closes one account.  Closing it drops the sessions it already had, so
        somebody removed is out now and not whenever their cookie expires."""
        with self.lock, self.connect() as c:
            row = c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()
            if row is None:
                raise HttpError(404, "no such account")
            if not allow and row["email"].lower() in self.admins:
                raise HttpError(403, "an admin account cannot be closed from here")
            c.execute("UPDATE users SET access=? WHERE id=?", (1 if allow else 0, user_id))
            if not allow:
                c.execute("DELETE FROM sessions WHERE user_id=?", (user_id,))
            return self.user_json(c.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone(), me=True)

    # -- invitations
    def invite_json(self, row, full: bool = False) -> dict:
        d = {"id": row["id"], "email": row["email"], "name": row["name"],
             "expires": row["expires"], "expired": row["expires"] < time.time()}
        if full:
            d.update(note=row["note"], created=row["created"], sent=row["sent"], accepted=row["accepted"])
        return d

    def _live_invite(self, c, token: str):
        """The row one token names, while it is still worth something."""
        if not isinstance(token, str) or not token.strip():
            raise HttpError(400, "that is not an invitation link")
        row = c.execute("SELECT * FROM invites WHERE token_hash=?", (token_hash(token.strip()),)).fetchone()
        if row is None:
            raise HttpError(404, "this invitation link is not valid")
        if row["accepted"]:
            raise HttpError(409, "this invitation has already been used")
        if row["expires"] < time.time():
            raise HttpError(410, "this invitation has expired; ask the site admin for another")
        return row

    def invite(self, token: str) -> dict:
        """What the registration form may know before anyone has an account: the address
        the admin named, and how long the link lasts."""
        with self.connect() as c:
            return self.invite_json(self._live_invite(c, token))

    def create_invite(self, admin, email: str, name: str = "", note: str = "") -> tuple[dict, str]:
        """Names one address.  Returns the invitation and the token that goes in the link;
        only its hash is stored, so a second copy of a link cannot be made from the
        database.  Inviting an address again replaces its invitation with a fresh one."""
        email, token, now = norm_email(email), secrets.token_urlsafe(32), time.time()
        with self.lock, self.connect() as c:
            if c.execute("SELECT 1 FROM users WHERE email=?", (email,)).fetchone():
                raise HttpError(409, "that email already has an account")
            c.execute("INSERT INTO invites(email,name,token_hash,note,invited_by,created,expires) "
                      "VALUES(?,?,?,?,?,?,?) ON CONFLICT(email) DO UPDATE SET "
                      "name=excluded.name, token_hash=excluded.token_hash, note=excluded.note, "
                      "invited_by=excluded.invited_by, created=excluded.created, expires=excluded.expires, sent=NULL",
                      (email, name, token_hash(token), note, admin["id"] if admin is not None else None,
                       now, now + INVITE_DAYS * 86400))
            row = c.execute("SELECT * FROM invites WHERE email=?", (email,)).fetchone()
        return self.invite_json(row, full=True), token

    def mark_sent(self, invite_id: int) -> None:
        with self.lock, self.connect() as c:
            c.execute("UPDATE invites SET sent=? WHERE id=?", (time.time(), invite_id))

    def revoke_invite(self, invite_id: int) -> None:
        with self.lock, self.connect() as c:
            row = c.execute("SELECT * FROM invites WHERE id=?", (invite_id,)).fetchone()
            if row is None:
                raise HttpError(404, "no such invitation")
            if row["accepted"]:
                raise HttpError(409, "that invitation was used; close the account instead")
            c.execute("DELETE FROM invites WHERE id=?", (invite_id,))

    def invites(self) -> list[dict]:
        with self.connect() as c:
            return [self.invite_json(r, full=True) for r in c.execute("SELECT * FROM invites ORDER BY id DESC")]

    def accept_invite(self, token: str, name: str, password: str) -> dict:
        """The only way an account is made from the web.  The token decides the address,
        so the person following the link cannot register as somebody else, and the check
        and the spending of it happen together."""
        with self.lock, self.connect() as c:
            inv = self._live_invite(c, token)
            if c.execute("SELECT 1 FROM users WHERE email=?", (inv["email"],)).fetchone():
                raise HttpError(409, "an account with this email already exists")
            n = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            cur = c.execute("INSERT INTO users(email,name,pw,color,created,access) VALUES(?,?,?,?,?,1)",
                            (inv["email"], name, hash_password(password), n % N_COLOURS, time.time()))
            c.execute("UPDATE invites SET accepted=?, user_id=? WHERE id=?", (time.time(), cur.lastrowid, inv["id"]))
            return self.user_json(c.execute("SELECT * FROM users WHERE id=?", (cur.lastrowid,)).fetchone(), me=True)

    def set_password(self, email: str, password: str, name: str | None = None) -> dict:
        """The command line's `passwd`: set or reset, creating the account if needed."""
        email = email.strip().lower()
        with self.lock, self.connect() as c:
            row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
            if row is None:
                n = c.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                c.execute("INSERT INTO users(email,name,pw,color,created) VALUES(?,?,?,?,?)",
                          (email, (name or email.split("@")[0]).strip(), hash_password(password), n % N_COLOURS, time.time()))
            else:
                c.execute("UPDATE users SET pw=? WHERE id=?", (hash_password(password), row["id"]))
                if name:
                    c.execute("UPDATE users SET name=? WHERE id=?", (name.strip(), row["id"]))
                c.execute("DELETE FROM sessions WHERE user_id=?", (row["id"],))
            return self.user_json(c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone(), me=True)

    def login(self, email: str, password: str) -> tuple[dict, str]:
        email = email.strip().lower()
        with self.connect() as c:
            row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row is None or not check_password(password, row["pw"]):
            raise HttpError(401, "wrong email or password")
        if not self.may_sign_in(row):
            raise HttpError(403, "this account is closed; ask the site admin for an invitation")
        return self.user_json(row, me=True), self.open_session(row["id"])

    def open_session(self, user_id: int) -> str:
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self.lock, self.connect() as c:
            c.execute("DELETE FROM sessions WHERE expires < ?", (now,))
            c.execute("INSERT INTO sessions(token_hash,user_id,created,expires) VALUES(?,?,?,?)",
                      (token_hash(token), user_id, now, now + SESSION_DAYS * 86400))
        return token

    def close_session(self, token: str) -> None:
        with self.lock, self.connect() as c:
            c.execute("DELETE FROM sessions WHERE token_hash=?", (token_hash(token),))

    def user_of(self, token: str | None):
        if not token:
            return None
        with self.connect() as c:
            row = c.execute("SELECT u.* FROM sessions s JOIN users u ON u.id=s.user_id "
                            "WHERE s.token_hash=? AND s.expires > ?", (token_hash(token), time.time())).fetchone()
        return row if row is not None and self.may_sign_in(row) else None

    def change_password(self, user, old: str, new: str, keep_token: str) -> None:
        if not check_password(old, user["pw"]):
            raise HttpError(403, "the current password is wrong")
        with self.lock, self.connect() as c:
            c.execute("UPDATE users SET pw=? WHERE id=?", (hash_password(new), user["id"]))
            # every other session of this account ends; the one that changed it stays
            c.execute("DELETE FROM sessions WHERE user_id=? AND token_hash<>?", (user["id"], token_hash(keep_token)))

    def users(self) -> list[dict]:
        with self.connect() as c:
            return [dict(self.user_json(r, me=True), created=r["created"]) for r in c.execute("SELECT * FROM users ORDER BY id")]

    # -- threads
    def thread_rows(self, c, where: str, args: tuple) -> list[dict]:
        out = []
        for t in c.execute(f"SELECT t.*, u.name, u.color, u.email FROM threads t JOIN users u ON u.id=t.user_id {where} ", args):
            cs = [{"id": r["id"], "text": r["text"], "created": r["created"],
                   "user": {"id": r["user_id"], "name": r["name"], "color": r["color"]}}
                  for r in c.execute("SELECT c.*, u.name, u.color FROM comments c JOIN users u ON u.id=c.user_id "
                                     "WHERE c.thread_id=? ORDER BY c.id", (t["id"],))]
            done = None
            if t["resolved"]:
                by = c.execute("SELECT id, name, color FROM users WHERE id=?", (t["resolved_by"],)).fetchone()
                done = {"at": t["resolved"],
                        "by": {"id": by["id"], "name": by["name"], "color": by["color"]} if by else None}
            out.append({"id": t["id"], "page": t["page"], "anchor": json.loads(t["anchor"]), "created": t["created"],
                        "user": {"id": t["user_id"], "name": t["name"], "color": t["color"]},
                        "resolved": done, "comments": cs})
        return out

    def threads(self, page: str) -> list[dict]:
        with self.connect() as c:
            return self.thread_rows(c, "WHERE t.page=? ORDER BY t.id", (page,))

    def all_threads(self, limit: int = 500) -> list[dict]:
        with self.connect() as c:
            return self.thread_rows(c, "ORDER BY t.id DESC LIMIT ?", (limit,))

    def thread(self, tid: int) -> dict:
        with self.connect() as c:
            rows = self.thread_rows(c, "WHERE t.id=?", (tid,))
        if not rows:
            raise HttpError(404, "no such thread")
        return rows[0]

    def _credit(self, c, comment_id: int, thread_id: int, user, page: str, text: str, when: float) -> None:
        """The ledger: one row per comment, written the moment it is posted and never taken
        out.  Addressing a comment deletes it from the page it was pinned to; the credit for
        having noticed the thing stays here, which is the whole point of keeping it apart."""
        c.execute("INSERT OR IGNORE INTO credits(comment_id,thread_id,user_id,name,page,text,created) "
                  "VALUES(?,?,?,?,?,?,?)",
                  (comment_id, thread_id, user["id"], user["name"], page, text, when))

    def create_thread(self, user, page: str, anchor: dict, text: str) -> dict:
        now = time.time()
        with self.lock, self.connect() as c:
            cur = c.execute("INSERT INTO threads(page,anchor,user_id,created) VALUES(?,?,?,?)",
                            (page, json.dumps(anchor, separators=(",", ":")), user["id"], now))
            tid = cur.lastrowid
            cm = c.execute("INSERT INTO comments(thread_id,user_id,text,created) VALUES(?,?,?,?)", (tid, user["id"], text, now))
            self._credit(c, cm.lastrowid, tid, user, page, text, now)
        return self.thread(tid)

    def create_comment(self, user, tid: int, text: str) -> dict:
        with self.lock, self.connect() as c:
            t = c.execute("SELECT * FROM threads WHERE id=?", (tid,)).fetchone()
            if t is None:
                raise HttpError(404, "no such thread")
            now = time.time()
            cur = c.execute("INSERT INTO comments(thread_id,user_id,text,created) VALUES(?,?,?,?)",
                            (tid, user["id"], text, now))
            self._credit(c, cur.lastrowid, tid, user, t["page"], text, now)
            r = c.execute("SELECT c.*, u.name, u.color FROM comments c JOIN users u ON u.id=c.user_id WHERE c.id=?",
                          (cur.lastrowid,)).fetchone()
        return {"id": r["id"], "text": r["text"], "created": r["created"],
                "user": {"id": r["user_id"], "name": r["name"], "color": r["color"]}}

    def credit(self, limit: int = 400) -> dict:
        """Who has said something about this site, and how often.  Counted from the ledger,
        so a comment that has been dealt with and taken off the page still counts."""
        with self.connect() as c:
            live = {r["id"]: r for r in c.execute("SELECT * FROM users")}
            people = []
            for r in c.execute(
                    "SELECT user_id, COUNT(*) AS total, "
                    "SUM(CASE WHEN removed IS NULL THEN 1 ELSE 0 END) AS open, "
                    "SUM(CASE WHEN removed IS NOT NULL THEN 1 ELSE 0 END) AS addressed, "
                    "MIN(created) AS first, MAX(created) AS last, MAX(id) AS seq "
                    "FROM credits GROUP BY user_id ORDER BY total DESC, seq"):
                u = live.get(r["user_id"])
                name = u["name"] if u else c.execute(
                    "SELECT name FROM credits WHERE user_id=? ORDER BY id DESC LIMIT 1", (r["user_id"],)).fetchone()[0]
                people.append({"id": r["user_id"], "name": name, "color": u["color"] if u else 0,
                               "total": r["total"], "open": r["open"], "addressed": r["addressed"],
                               "first": r["first"], "last": r["last"], "gone": u is None})
            items = [{"name": r["name"], "page": r["page"], "text": r["text"],
                      "created": r["created"], "removed": r["removed"]}
                     for r in c.execute("SELECT * FROM credits ORDER BY id DESC LIMIT ?", (limit,))]
        return {"people": people, "items": items,
                "total": sum(p["total"] for p in people),
                "addressed": sum(p["addressed"] for p in people)}

    def is_admin(self, user) -> bool:
        return user is not None and user["email"].lower() in self.admins

    def set_resolved(self, user, tid: int, resolved: bool) -> dict:
        """Mark a note as addressed, or reopen it.

        Anyone signed in may do it and the name is recorded, because the person who fixes a
        thing is usually not the person who reported it -- the author marking their own note
        would be the one case that does not happen.  It is reversible, and the text stays on
        the page either way: this is the "done" that is not deletion.

        The credit ledger follows, so the Credit page's *addressed* count means the same
        thing whether a note was marked or taken off the page.
        """
        with self.lock, self.connect() as c:
            t = c.execute("SELECT * FROM threads WHERE id=?", (tid,)).fetchone()
            if t is None:
                raise HttpError(404, "no such thread")
            now = time.time()
            if resolved:
                c.execute("UPDATE threads SET resolved=?, resolved_by=? WHERE id=?", (now, user["id"], tid))
                c.execute("UPDATE credits SET removed=? WHERE thread_id=? AND removed IS NULL", (now, tid))
            else:
                c.execute("UPDATE threads SET resolved=NULL, resolved_by=NULL WHERE id=?", (tid,))
                c.execute("UPDATE credits SET removed=NULL WHERE thread_id=?", (tid,))
        return self.thread(tid)

    def delete_thread(self, user, tid: int) -> None:
        with self.lock, self.connect() as c:
            t = c.execute("SELECT * FROM threads WHERE id=?", (tid,)).fetchone()
            if t is None:
                raise HttpError(404, "no such thread")
            if t["user_id"] != user["id"] and not self.is_admin(user):
                raise HttpError(403, "only the thread's author or an admin can delete it")
            c.execute("UPDATE credits SET removed=? WHERE thread_id=? AND removed IS NULL", (time.time(), tid))
            c.execute("DELETE FROM threads WHERE id=?", (tid,))

    def delete_comment(self, user, cid: int) -> dict:
        """Deletes one comment; a thread whose last comment goes is deleted with it.
        Returns {"thread": id, "gone": bool}."""
        with self.lock, self.connect() as c:
            r = c.execute("SELECT * FROM comments WHERE id=?", (cid,)).fetchone()
            if r is None:
                raise HttpError(404, "no such comment")
            if r["user_id"] != user["id"] and not self.is_admin(user):
                raise HttpError(403, "only the comment's author or an admin can delete it")
            c.execute("UPDATE credits SET removed=? WHERE comment_id=? AND removed IS NULL", (time.time(), cid))
            c.execute("DELETE FROM comments WHERE id=?", (cid,))
            left = c.execute("SELECT COUNT(*) FROM comments WHERE thread_id=?", (r["thread_id"],)).fetchone()[0]
            if left == 0:
                c.execute("UPDATE credits SET removed=? WHERE thread_id=? AND removed IS NULL", (time.time(), r["thread_id"]))
                c.execute("DELETE FROM threads WHERE id=?", (r["thread_id"],))
            return {"thread": r["thread_id"], "gone": left == 0}

    # -- discussions
    #
    # A post is a member's (user_id) or a visitor's (user_id NULL, `guest` the name they gave,
    # `key_hash` the hash of the key their browser keeps).  An account that is later deleted
    # leaves its posts standing under the name they were written with.
    def _author(self, c, row) -> dict:
        if row["user_id"] is not None:
            u = c.execute("SELECT id, name, color, email FROM users WHERE id=?", (row["user_id"],)).fetchone()
            if u is not None:
                return {"id": u["id"], "name": u["name"], "color": u["color"], "guest": False,
                        "admin": u["email"].lower() in self.admins}
        name = row["guest"] or "someone"
        return {"id": None, "name": name, "color": sum(name.encode("utf-8")) % N_COLOURS, "guest": True, "admin": False}

    def _may_change(self, row, user, key: str | None) -> bool:
        """Its author -- the account that wrote it, or the browser holding a visitor's key -- or an admin."""
        if self.is_admin(user):
            return True
        if row["user_id"] is not None:
            return user is not None and user["id"] == row["user_id"]
        return bool(key) and bool(row["key_hash"]) and hmac.compare_digest(token_hash(key), row["key_hash"])

    def _discussion_json(self, c, d, full: bool = False) -> dict:
        n = c.execute("SELECT COUNT(*) FROM replies WHERE discussion_id=?", (d["id"],)).fetchone()[0]
        out = {"id": d["id"], "category": d["category"], "title": d["title"], "author": self._author(c, d),
               "created": d["created"], "edited": d["edited"], "active": d["active"], "n_replies": n,
               "pinned": bool(d["pinned"]), "closed": d["closed"]}
        if full:
            out["body"] = d["body"]
            out["replies"] = [self._reply_json(c, r) for r in
                              c.execute("SELECT * FROM replies WHERE discussion_id=? ORDER BY id", (d["id"],))]
        else:
            out["excerpt"] = " ".join(d["body"].split())[:220]
        return out

    def _reply_json(self, c, r) -> dict:
        return {"id": r["id"], "body": r["body"], "author": self._author(c, r), "created": r["created"],
                "edited": r["edited"]}

    def discussions(self, category: str = "", q: str = "", offset: int = 0) -> dict:
        where, args = [], []
        if category:
            where.append("category=?")
            args.append(category)
        for word in q.split()[:6]:
            like = "%" + word.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
            where.append("(title LIKE ? ESCAPE '\\' OR body LIKE ? ESCAPE '\\')")
            args += [like, like]
        cond = ("WHERE " + " AND ".join(where)) if where else ""
        with self.connect() as c:
            total = c.execute(f"SELECT COUNT(*) FROM discussions {cond}", args).fetchone()[0]
            rows = [self._discussion_json(c, d) for d in c.execute(
                f"SELECT * FROM discussions {cond} ORDER BY pinned DESC, active DESC, id DESC LIMIT ? OFFSET ?",
                (*args, PAGE_SIZE, offset))]
            counts = {r["category"]: r["n"] for r in
                      c.execute("SELECT category, COUNT(*) AS n FROM discussions GROUP BY category")}
        return {"discussions": rows, "total": total, "counts": counts}

    def discussion(self, did: int) -> dict:
        with self.connect() as c:
            d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
            if d is None:
                raise HttpError(404, "no such discussion")
            return self._discussion_json(c, d, full=True)

    def _who(self, user, guest: str) -> tuple:
        """(user_id, guest name, key, key hash) for a new post: a member's is the account's, a visitor's
        gets a key."""
        if user is not None:
            return user["id"], "", None, ""
        key = secrets.token_urlsafe(24)
        return None, guest, key, token_hash(key)

    def create_discussion(self, user, guest: str, ip: str, category: str, title: str, body: str) -> tuple[dict, str | None]:
        uid, guest, key, kh = self._who(user, guest)
        now = time.time()
        with self.lock, self.connect() as c:
            cur = c.execute("INSERT INTO discussions(category,title,body,user_id,guest,key_hash,ip,created,active) "
                            "VALUES(?,?,?,?,?,?,?,?,?)", (category, title, body, uid, guest, kh, ip, now, now))
            did = cur.lastrowid
        return self.discussion(did), key

    def create_reply(self, user, guest: str, ip: str, did: int, body: str) -> tuple[dict, str | None]:
        uid, guest, key, kh = self._who(user, guest)
        now = time.time()
        with self.lock, self.connect() as c:
            d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
            if d is None:
                raise HttpError(404, "no such discussion")
            if d["closed"] and not self.is_admin(user):
                raise HttpError(403, "this discussion is closed")
            cur = c.execute("INSERT INTO replies(discussion_id,body,user_id,guest,key_hash,ip,created) VALUES(?,?,?,?,?,?,?)",
                            (did, body, uid, guest, kh, ip, now))
            c.execute("UPDATE discussions SET active=? WHERE id=?", (now, did))
            r = c.execute("SELECT * FROM replies WHERE id=?", (cur.lastrowid,)).fetchone()
            return self._reply_json(c, r), key

    def edit_discussion(self, user, key, did: int, title, body, category) -> dict:
        with self.lock, self.connect() as c:
            d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
            if d is None:
                raise HttpError(404, "no such discussion")
            if not self._may_change(d, user, key):
                raise HttpError(403, "only its author or an admin can change a discussion")
            c.execute("UPDATE discussions SET title=?, body=?, category=?, edited=? WHERE id=?",
                      (d["title"] if title is None else title, d["body"] if body is None else body,
                       d["category"] if category is None else category, time.time(), did))
        return self.discussion(did)

    def edit_reply(self, user, key, rid: int, body: str) -> dict:
        with self.lock, self.connect() as c:
            r = c.execute("SELECT * FROM replies WHERE id=?", (rid,)).fetchone()
            if r is None:
                raise HttpError(404, "no such reply")
            if not self._may_change(r, user, key):
                raise HttpError(403, "only its author or an admin can change a reply")
            c.execute("UPDATE replies SET body=?, edited=? WHERE id=?", (body, time.time(), rid))
            return self._reply_json(c, c.execute("SELECT * FROM replies WHERE id=?", (rid,)).fetchone())

    def delete_discussion(self, user, key, did: int) -> None:
        with self.lock, self.connect() as c:
            d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
            if d is None:
                raise HttpError(404, "no such discussion")
            if not self._may_change(d, user, key):
                raise HttpError(403, "only its author or an admin can delete a discussion")
            c.execute("DELETE FROM discussions WHERE id=?", (did,))

    def delete_reply(self, user, key, rid: int) -> None:
        with self.lock, self.connect() as c:
            r = c.execute("SELECT * FROM replies WHERE id=?", (rid,)).fetchone()
            if r is None:
                raise HttpError(404, "no such reply")
            if not self._may_change(r, user, key):
                raise HttpError(403, "only its author or an admin can delete a reply")
            c.execute("DELETE FROM replies WHERE id=?", (rid,))

    def set_discussion_state(self, user, key, did: int, pinned, closed) -> dict:
        """Pinning is an admin's; closing is an admin's or the author's, and is undone the same way."""
        with self.lock, self.connect() as c:
            d = c.execute("SELECT * FROM discussions WHERE id=?", (did,)).fetchone()
            if d is None:
                raise HttpError(404, "no such discussion")
            if pinned is not None:
                if not self.is_admin(user):
                    raise HttpError(403, "only an admin pins a discussion")
                c.execute("UPDATE discussions SET pinned=? WHERE id=?", (1 if pinned else 0, did))
            if closed is not None:
                if not self._may_change(d, user, key):
                    raise HttpError(403, "only its author or an admin closes a discussion")
                c.execute("UPDATE discussions SET closed=? WHERE id=?", (time.time() if closed else None, did))
        return self.discussion(did)

    # -- files: a figure or a design a post carries
    def stored_bytes(self) -> int:
        with self.connect() as c:
            return c.execute("SELECT COALESCE(SUM(size), 0) FROM files").fetchone()[0]

    def sweep_files(self, grace: float | None = None) -> int:
        """Drops the files no post names: what a deleted post held, and what was uploaded and
        never posted.  A file younger than `grace` seconds is left, for the post still being
        written around it.  Returns how many went."""
        with self.lock, self.connect() as c:
            cut = time.time() - (FILE_GRACE if grace is None else grace)
            old = [r["id"] for r in c.execute("SELECT id FROM files WHERE created <= ?", (cut,))]
            if not old:
                return 0
            named: set[str] = set()
            for table in ("discussions", "replies"):
                for r in c.execute(f"SELECT body FROM {table}"):
                    named.update(FILE_ID_RE.findall(r["body"]))
            gone = [(fid,) for fid in old if fid not in named]
            c.executemany("DELETE FROM files WHERE id=?", gone)
        return len(gone)

    def add_file(self, user, ip: str, kind: str, mime: str, name: str, data: bytes, cap: int) -> dict:
        used = self.stored_bytes()
        if used + len(data) > cap and self.sweep_files():
            used = self.stored_bytes()                 # room made by what nobody names any more
        with self.lock, self.connect() as c:
            if used + len(data) > cap:
                raise HttpError(507, "the site's store for figures and designs is full; tell the site admin")
            fid = secrets.token_hex(10)
            c.execute("INSERT INTO files(id,kind,mime,name,size,data,user_id,ip,created) VALUES(?,?,?,?,?,?,?,?,?)",
                      (fid, kind, mime, name, len(data), data, user["id"] if user is not None else None, ip, time.time()))
        return {"id": fid, "kind": kind, "mime": mime, "name": name, "size": len(data), "url": f"/api/discuss/file/{fid}"}

    def file(self, fid: str):
        with self.connect() as c:
            row = c.execute("SELECT * FROM files WHERE id=?", (fid,)).fetchone()
        if row is None:
            raise HttpError(404, "no such file")
        return row

    # -- the course
    def progress(self, user_id: int) -> dict:
        """One reader's course: stars per lesson, when each was first done, the last change."""
        with self.connect() as c:
            rows = c.execute("SELECT lesson, stars, first_done, updated FROM progress WHERE user_id=? "
                             "ORDER BY first_done", (user_id,)).fetchall()
        # `updated` is the COURSE's last change (the Learn page's "last exercise finished"): a
        # namespaced row (the book's exercises) is progress too, but not in the course
        course = [r for r in rows if COURSE_RE.match(r["lesson"])]
        return {"stars": {r["lesson"]: r["stars"] for r in rows},
                "done": {r["lesson"]: r["first_done"] for r in rows},
                "updated": max((r["updated"] for r in course), default=None)}

    def record_progress(self, user_id: int, stars: dict) -> dict:
        """Raises each lesson to the stars given, never lowers one: two browsers, or one
        that is out of date, can only add to what the account has."""
        now = time.time()
        with self.lock, self.connect() as c:
            for lesson, n in stars.items():
                c.execute("INSERT INTO progress(user_id,lesson,stars,first_done,updated) VALUES(?,?,?,?,?) "
                          "ON CONFLICT(user_id,lesson) DO UPDATE SET stars=excluded.stars, updated=excluded.updated "
                          "WHERE excluded.stars > progress.stars", (user_id, lesson, n, now, now))
        return self.progress(user_id)

    def learners(self) -> list[dict]:
        """Everybody who has done at least one lesson, furthest first (the `progress` CLI)."""
        with self.connect() as c:
            return [dict(r) for r in c.execute(
                "SELECT u.id, u.email, u.name, COUNT(*) AS lessons, SUM(p.stars) AS stars, MAX(p.updated) AS updated "
                "FROM progress p JOIN users u ON u.id=p.user_id GROUP BY u.id ORDER BY lessons DESC, stars DESC")]


# ------------------------------------------------------------------------- the mail

class Mailer:
    """The one thing that ever leaves this host: the invitation.  Any relay that speaks
    SMTP will do -- Gmail with an app password on smtp.gmail.com:587, or a transactional
    provider -- and its password comes from a file or the environment, never the command
    line, where `ps` would show it.  With no relay configured `ready` is false: the
    invitation is still made, and the admin copies its link out of the panel by hand."""

    def __init__(self, host: str = "", port: int = 587, user: str = "", password: str = "",
                 sender: str = "", mode: str = "starttls", timeout: int = 20):
        self.host, self.port = host.strip(), int(port)
        self.user, self.password = user.strip(), password.strip()
        self.sender = (sender or user).strip()
        self.mode, self.timeout = mode, timeout

    def ready(self) -> bool:
        return bool(self.host and self.sender)

    def send(self, to: str, subject: str, body: str, reply_to: str = "") -> None:
        if not self.ready():
            raise HttpError(503, "no mail relay is configured; copy the link instead")
        msg = EmailMessage()
        msg["From"] = formataddr(("QCCD studio", self.sender))
        msg["To"] = to
        msg["Subject"] = subject
        if reply_to:
            msg["Reply-To"] = reply_to
        msg.set_content(body)
        try:
            if self.mode == "ssl":
                smtp = smtplib.SMTP_SSL(self.host, self.port, timeout=self.timeout,
                                        context=ssl_mod.create_default_context())
            else:
                smtp = smtplib.SMTP(self.host, self.port, timeout=self.timeout)
            with smtp:
                smtp.ehlo()
                if self.mode == "starttls":
                    smtp.starttls(context=ssl_mod.create_default_context())
                    smtp.ehlo()
                if self.user and self.password:
                    smtp.login(self.user, self.password)
                smtp.send_message(msg)
        except (smtplib.SMTPException, OSError, ssl_mod.SSLError) as e:
            raise HttpError(502, f"the relay refused the message: {type(e).__name__}: {e}")


def invite_mail(site: str, link: str, inviter: str, expires: float, note: str = "") -> tuple[str, str]:
    """The subject and the body of that message: what it is, the link, and when it dies."""
    host = site.split("://", 1)[-1].rstrip("/")
    lines = [f"{inviter or 'The site admin'} has invited you to {host}, the QCCD architecture study.", ""]
    if note:
        lines += [note, ""]
    lines += ["This link makes your account.  It works once, and only until "
              + time.strftime("%d %B %Y", time.localtime(expires)) + ":", "",
              "    " + link, "",
              "The site is open to invited readers only.  Your name appears on the comments",
              "you leave, and nothing else about you is kept.", "",
              "If you were not expecting this, nothing happens unless you follow the link."]
    return f"You are invited to {host}", "\n".join(lines) + "\n"


# ------------------------------------------------------------------------- validation

def norm_page(page) -> str:
    if not isinstance(page, str) or not page.startswith("/") or len(page) > MAX_PAGE or any(ch in page for ch in "\r\n\t"):
        raise HttpError(400, "page must be a site path")
    if page.endswith("/index.html"):
        page = page[:-len("index.html")]
    return page


def norm_text(text) -> str:
    if not isinstance(text, str):
        raise HttpError(400, "text must be a string")
    text = text.strip()
    if not text:
        raise HttpError(400, "the comment is empty")
    if len(text) > MAX_TEXT:
        raise HttpError(400, f"a comment is at most {MAX_TEXT} characters")
    return text


def norm_email(email) -> str:
    if not isinstance(email, str) or len(email) > 200 or not EMAIL_RE.match(email.strip()):
        raise HttpError(400, "that is not an email address")
    return email.strip().lower()


def norm_password(pw) -> str:
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD:
        raise HttpError(400, f"the password needs at least {MIN_PASSWORD} characters")
    if len(pw) > 200:
        raise HttpError(400, "the password is too long")
    return pw


def norm_name(name) -> str:
    if not isinstance(name, str):
        raise HttpError(400, "name must be a string")
    name = " ".join(name.split())
    if len(name) < 2 or len(name) > MAX_NAME:
        raise HttpError(400, f"the name is 2 to {MAX_NAME} characters")
    return name


def norm_note(note) -> str:
    if note is None:
        return ""
    if not isinstance(note, str):
        raise HttpError(400, "the note must be a string")
    note = note.strip()
    if len(note) > MAX_NOTE:
        raise HttpError(400, f"the note is at most {MAX_NOTE} characters")
    return note


def norm_anchor(anchor) -> dict:
    if not isinstance(anchor, dict):
        raise HttpError(400, "anchor must be an object")
    if len(json.dumps(anchor)) > MAX_ANCHOR:
        raise HttpError(400, "the anchor is too large")
    return anchor


def norm_category(cat) -> str:
    if not isinstance(cat, str) or cat not in DISCUSS_CATEGORIES:
        raise HttpError(400, "category is one of: " + ", ".join(DISCUSS_CATEGORIES))
    return cat


def norm_title(title) -> str:
    if not isinstance(title, str):
        raise HttpError(400, "title must be a string")
    title = " ".join(title.split())
    if len(title) < 4:
        raise HttpError(400, "the title needs at least 4 characters")
    if len(title) > MAX_TITLE:
        raise HttpError(400, f"the title is at most {MAX_TITLE} characters")
    return title


def norm_post(body) -> str:
    if not isinstance(body, str):
        raise HttpError(400, "body must be a string")
    body = body.replace("\r\n", "\n").replace("\r", "\n").strip()
    if not body:
        raise HttpError(400, "the post is empty")
    if len(body) > MAX_POST:
        raise HttpError(400, f"a post is at most {MAX_POST} characters")
    if "\x00" in body:
        raise HttpError(400, "the post holds a character that is not text")
    return body


def norm_filename(name, fallback: str) -> str:
    """A file's display name: what is left of the name it came with once everything but plain
    filename characters is dropped.  It is never used as a path."""
    name = re.sub(r"[^A-Za-z0-9._ -]", "", name if isinstance(name, str) else "").strip(" .")[:MAX_FILENAME]
    return name or fallback


def sniff_image(data: bytes):
    """(mime, extension) of a figure, read off its first bytes; None when it is none of the four."""
    for magic, mime, ext in IMAGE_MAGIC:
        if data.startswith(magic):
            return mime, ext
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp", "webp"
    return None


def norm_stars(stars) -> dict:
    """{lesson id: stars 0..3}; a zero is dropped, since it records nothing."""
    if not isinstance(stars, dict):
        raise HttpError(400, "stars must be an object")
    if len(stars) > MAX_LESSONS:
        raise HttpError(400, f"at most {MAX_LESSONS} lessons")
    out = {}
    for k, v in stars.items():
        if not isinstance(k, str) or not LESSON_RE.match(k):
            raise HttpError(400, "a lesson is a letter and a number, like B2, or a namespaced id, like book:V2.1.ex4")
        if isinstance(v, bool) or not isinstance(v, int) or not 0 <= v <= MAX_STARS:
            raise HttpError(400, f"stars are a whole number from 0 to {MAX_STARS}")
        if v:
            out[k] = v
    return out


# ------------------------------------------------------------------------- the server

class RateLimit:
    def __init__(self):
        self.hits: dict[str, deque] = {}
        self.lock = threading.Lock()

    def check(self, key: str, attempts: int = ATTEMPTS, window: float = ATTEMPT_WINDOW,
              message: str = "too many attempts; try again later") -> None:
        now = time.time()
        with self.lock:
            q = self.hits.setdefault(key, deque())
            while q and q[0] < now - window:
                q.popleft()
            if len(q) >= attempts:
                raise HttpError(429, message)
            q.append(now)


class App:
    def __init__(self, store: Store, secure: bool, proxied: bool,
                 site: str = DEFAULT_SITE, mailer: Mailer | None = None,
                 discuss: str = "members", discuss_notify: bool = False, store_mb: int = STORE_MB):
        self.store, self.secure, self.proxied = store, secure, proxied
        self.site = (site or DEFAULT_SITE).rstrip("/")
        self.mailer = mailer or Mailer()
        self.limit = RateLimit()
        if discuss not in ("members", "anyone"):
            raise ValueError("discuss is members or anyone")
        # who may write a discussion: a signed-in account, or a visitor too
        self.discuss, self.discuss_notify, self.store_cap = discuss, discuss_notify, int(store_mb) * 1024 * 1024
        self.routes = [
            ("GET", re.compile(r"^/api/health$"), self.health),
            ("GET", re.compile(r"^/api/me$"), self.me),
            ("GET", re.compile(r"^/api/authz$"), self.authz),
            ("GET", re.compile(r"^/api/invite$"), self.invite_show),
            ("POST", re.compile(r"^/api/register$"), self.register),
            ("POST", re.compile(r"^/api/login$"), self.login),
            ("POST", re.compile(r"^/api/logout$"), self.logout),
            ("POST", re.compile(r"^/api/password$"), self.password),
            ("GET", re.compile(r"^/api/credit$"), self.credit),
            ("GET", re.compile(r"^/api/threads$"), self.threads),
            ("POST", re.compile(r"^/api/threads$"), self.thread_create),
            ("POST", re.compile(r"^/api/threads/(\d+)/comments$"), self.comment_create),
            ("POST", re.compile(r"^/api/threads/(\d+)/resolve$"), self.thread_resolve),
            ("DELETE", re.compile(r"^/api/threads/(\d+)$"), self.thread_delete),
            ("DELETE", re.compile(r"^/api/comments/(\d+)$"), self.comment_delete),
            ("GET", re.compile(r"^/api/admin/threads$"), self.admin_threads),
            ("GET", re.compile(r"^/api/admin/people$"), self.admin_people),
            ("POST", re.compile(r"^/api/admin/invites$"), self.admin_invite),
            ("DELETE", re.compile(r"^/api/admin/invites/(\d+)$"), self.admin_invite_delete),
            ("POST", re.compile(r"^/api/admin/users/(\d+)/access$"), self.admin_access),
            ("POST", re.compile(r"^/api/leaderboard/grant$"), self.leaderboard_grant),
            ("GET", re.compile(r"^/api/progress$"), self.progress),
            ("POST", re.compile(r"^/api/progress$"), self.progress_record),
            ("GET", re.compile(r"^/api/discuss$"), self.discuss_list),
            ("POST", re.compile(r"^/api/discuss$"), self.discuss_create),
            ("POST", re.compile(r"^/api/discuss/upload$"), self.discuss_upload),
            ("GET", re.compile(r"^/api/discuss/file/([0-9a-f]{20})$"), self.discuss_file),
            ("GET", re.compile(r"^/api/discuss/(\d+)$"), self.discuss_show),
            ("DELETE", re.compile(r"^/api/discuss/(\d+)$"), self.discuss_delete),
            ("POST", re.compile(r"^/api/discuss/(\d+)/replies$"), self.discuss_reply),
            ("POST", re.compile(r"^/api/discuss/(\d+)/edit$"), self.discuss_edit),
            ("POST", re.compile(r"^/api/discuss/(\d+)/state$"), self.discuss_state),
            ("POST", re.compile(r"^/api/discuss/replies/(\d+)/edit$"), self.discuss_reply_edit),
            ("DELETE", re.compile(r"^/api/discuss/replies/(\d+)$"), self.discuss_reply_delete),
        ]

    def body_limit(self, path: str) -> int:
        """How large a request to `path` may be: a file is larger than a post, a post than a comment."""
        if path == "/api/discuss/upload":
            return MAX_IMAGE
        if path.startswith("/api/discuss"):
            return MAX_POST_BODY
        return MAX_BODY

    # each handler: (req, *groups) -> (status, body dict, extra headers list)
    def health(self, req):
        return 200, {"ok": True}, []

    def me(self, req):
        return 200, {"user": self.store.user_json(req.user, me=True) if req.user else None}, []

    def authz(self, req):
        """May the reader this request's cookie names see what `need` guards?  nginx asks, as a
        subrequest, before it serves a page that is not for every visitor; it reads the status
        and nothing else.  `member` is any signed-in account; any other word is a permission
        that account must have been granted."""
        need = (req.query.get("need") or [""])[0]
        if need != "member" and need not in PERMS:
            raise HttpError(400, "need must be member or a permission")
        u = req.require_user()                                  # 401: nobody is signed in
        if need != "member" and need not in self.store.perms_of(u["id"]):
            raise HttpError(403, "this account has not been given that")
        return 200, {"ok": True}, []

    def invite_show(self, req):
        """What the link is worth, before anybody has an account: the address it is for."""
        self.limit.check("invite:" + req.ip)
        return 200, {"invite": self.store.invite((req.query.get("token") or [""])[0])}, []

    def register(self, req):
        """Only an invitation makes an account, and it decides the address."""
        self.limit.check("reg:" + req.ip)
        b = req.json()
        name, pw = norm_name(b.get("name")), norm_password(b.get("password"))
        user = self.store.accept_invite(b.get("token"), name, pw)
        token = self.store.open_session(user["id"])
        return 200, {"user": user}, [self.cookie(token)]

    def login(self, req):
        self.limit.check("login:" + req.ip)
        b = req.json()
        email, pw = norm_email(b.get("email")), b.get("password")
        if not isinstance(pw, str):
            raise HttpError(400, "password must be a string")
        user, token = self.store.login(email, pw)
        return 200, {"user": user}, [self.cookie(token)]

    def logout(self, req):
        if req.token:
            self.store.close_session(req.token)
        return 200, {"ok": True}, [self.cookie("", clear=True)]

    def password(self, req):
        u = req.require_user()
        b = req.json()
        old, new = b.get("old"), norm_password(b.get("new"))
        if not isinstance(old, str):
            raise HttpError(400, "old must be a string")
        self.store.change_password(u, old, new, req.token)
        return 200, {"ok": True}, []

    def credit(self, req):
        """Open to anyone signed in: the site is by invitation, so that is the collaborators."""
        req.require_user()
        return 200, self.store.credit(), []

    def progress(self, req):
        """The reader's own course.  Nobody signed in is an answer, not an error."""
        if not req.user:
            return 200, {"user": None, "progress": None}, []
        return 200, {"user": self.store.user_json(req.user, me=True),
                     "progress": self.store.progress(req.user["id"])}, []

    def progress_record(self, req):
        u = req.require_user()
        stars = norm_stars(req.json().get("stars"))
        return 200, {"progress": self.store.record_progress(u["id"], stars)}, []

    def threads(self, req):
        req.require_user()
        page = norm_page((req.query.get("page") or [""])[0])
        return 200, {"threads": self.store.threads(page)}, []

    def thread_create(self, req):
        u = req.require_user()
        b = req.json()
        t = self.store.create_thread(u, norm_page(b.get("page")), norm_anchor(b.get("anchor")), norm_text(b.get("text")))
        return 200, {"thread": t}, []

    def comment_create(self, req, tid):
        u = req.require_user()
        b = req.json()
        return 200, {"comment": self.store.create_comment(u, int(tid), norm_text(b.get("text")))}, []

    def thread_resolve(self, req, tid):
        u = req.require_user()
        b = req.json()
        want = b.get("resolved", True)
        if not isinstance(want, bool):
            raise HttpError(400, "resolved must be true or false")
        return 200, {"thread": self.store.set_resolved(u, int(tid), want)}, []

    def thread_delete(self, req, tid):
        self.store.delete_thread(req.require_user(), int(tid))
        return 200, {"ok": True}, []

    def comment_delete(self, req, cid):
        return 200, self.store.delete_comment(req.require_user(), int(cid)), []

    # -- discussions: read by anybody, written by whoever `--discuss` lets
    def _policy(self, req) -> dict:
        return {"post": self.discuss, "may_post": req.user is not None or self.discuss == "anyone",
                "max_post": MAX_POST, "max_title": MAX_TITLE, "max_image": MAX_IMAGE, "max_design": MAX_DESIGN}

    def _writer(self, req, body: dict, what: str = "post") -> str:
        """Lets the request write, or refuses it; returns the name a visitor writes under ("" for a
        member).  A visitor is counted per address, far more tightly than a member."""
        if req.user is None and self.discuss != "anyone":
            raise HttpError(401, "sign in to write here")
        who = "member" if req.user is not None else "guest"
        ident = f"u{req.user['id']}" if req.user is not None else req.ip
        rate = UPLOAD_RATE if what == "upload" else POST_RATE
        self.limit.check(f"discuss-{what}:{ident}", rate[who], rate["window"],
                         "that is a lot at once; wait a few minutes and try again")
        if what == "post":
            self.limit.check(f"discuss-day:{ident}", POST_DAY[who], POST_DAY["window"],
                             "that is enough for one day; come back tomorrow")
        if req.user is not None or what == "upload":
            return ""
        if body.get("website"):                                # a field no person sees or fills in
            raise HttpError(400, "the post was refused")
        return norm_name(body.get("name"))

    def _key(self, req, body: dict | None = None):
        """A visitor's key for the post they wrote.  It travels in the request's body, never in its
        address: the address is what the log keeps."""
        k = (body or {}).get("key")
        return k if isinstance(k, str) and len(k) <= 200 else None

    def discuss_list(self, req):
        cat = (req.query.get("category") or [""])[0]
        if cat and cat not in DISCUSS_CATEGORIES:
            raise HttpError(400, "no such category")
        q = (req.query.get("q") or [""])[0][:200]
        try:
            offset = max(0, int((req.query.get("offset") or ["0"])[0]))
        except ValueError:
            raise HttpError(400, "offset must be a number")
        out = self.store.discussions(cat, q, offset)
        out["categories"] = [{"key": k, "title": t, "about": a, "n": out["counts"].get(k, 0)}
                             for k, (t, a) in DISCUSS_CATEGORIES.items()]
        del out["counts"]
        out["policy"] = self._policy(req)
        out["page_size"] = PAGE_SIZE
        return 200, out, []

    def discuss_show(self, req, did):
        return 200, {"discussion": self.store.discussion(int(did)), "policy": self._policy(req)}, []

    def discuss_create(self, req):
        b = req.json()
        guest = self._writer(req, b)
        d, key = self.store.create_discussion(req.user, guest, req.ip, norm_category(b.get("category")),
                                              norm_title(b.get("title")), norm_post(b.get("body")))
        self._notify(d)
        return 200, {"discussion": d, **({"key": key} if key else {})}, []

    def discuss_reply(self, req, did):
        b = req.json()
        guest = self._writer(req, b)
        r, key = self.store.create_reply(req.user, guest, req.ip, int(did), norm_post(b.get("body")))
        return 200, {"reply": r, **({"key": key} if key else {})}, []

    def discuss_edit(self, req, did):
        b = req.json()
        title = norm_title(b["title"]) if "title" in b else None
        body = norm_post(b["body"]) if "body" in b else None
        cat = norm_category(b["category"]) if "category" in b else None
        return 200, {"discussion": self.store.edit_discussion(req.user, self._key(req, b), int(did), title, body, cat)}, []

    def discuss_reply_edit(self, req, rid):
        b = req.json()
        return 200, {"reply": self.store.edit_reply(req.user, self._key(req, b), int(rid), norm_post(b.get("body")))}, []

    def discuss_delete(self, req, did):
        self.store.delete_discussion(req.user, self._key(req, req.json()), int(did))
        self.store.sweep_files()                       # what only it named, once old enough
        return 200, {"ok": True}, []

    def discuss_reply_delete(self, req, rid):
        self.store.delete_reply(req.user, self._key(req, req.json()), int(rid))
        self.store.sweep_files()                       # what only it named, once old enough
        return 200, {"ok": True}, []

    def discuss_state(self, req, did):
        b = req.json()
        pinned, closed = b.get("pinned"), b.get("closed")
        if not all(v is None or isinstance(v, bool) for v in (pinned, closed)) or (pinned is None and closed is None):
            raise HttpError(400, "say pinned or closed, true or false")
        return 200, {"discussion": self.store.set_discussion_state(req.user, self._key(req, b), int(did), pinned, closed)}, []

    def discuss_upload(self, req):
        """A figure or a design, as the request's body.  What it is comes from its bytes."""
        self._writer(req, {}, what="upload")
        kind = (req.query.get("kind") or ["image"])[0]
        data = req.raw
        if not data:
            raise HttpError(400, "the file is empty")
        name = (req.query.get("name") or [""])[0]
        if kind == "image":
            got = sniff_image(data)
            if got is None:
                raise HttpError(415, "a figure is a PNG, JPEG, GIF or WebP image (export an SVG as PNG)")
            mime, ext = got
            name = norm_filename(name, f"figure.{ext}")
        elif kind == "design":
            if len(data) > MAX_DESIGN:
                raise HttpError(413, f"a design is at most {MAX_DESIGN // 1024} KB")
            try:
                doc = json.loads(data.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                raise HttpError(415, "a design is the JSON file the Studio saves")
            if not isinstance(doc, dict) or doc.get("kind") != "qccd.studio":
                raise HttpError(415, "a design is the JSON file the Studio saves (kind qccd.studio)")
            mime, name = "application/json", norm_filename(name, "design.json")
        else:
            raise HttpError(400, "kind is image or design")
        return 200, {"file": self.store.add_file(req.user, req.ip, kind, mime, name, data, self.store_cap)}, []

    def discuss_file(self, req, fid):
        """The file, as what its bytes are and nothing more: never sniffed, never run, kept by the
        browser for good (an id names one content)."""
        row = self.store.file(fid)
        return 200, bytes(row["data"]), [
            ("Content-Type", row["mime"]), ("Cache-Control", "public, max-age=31536000, immutable"),
            ("Content-Security-Policy", "default-src 'none'; sandbox"),
            ("Content-Disposition", ("inline" if row["kind"] == "image" else "attachment") + f'; filename="{row["name"]}"')]

    def _notify(self, d: dict) -> None:
        """Tells the admins a discussion was started (`--discuss-notify`), so an open form is watched.
        A relay that is slow or refuses is not the writer's problem: it runs beside the answer."""
        if not self.discuss_notify or not self.mailer.ready() or not self.store.admins:
            return
        subject = f"[qccd.academy] new discussion: {d['title']}"
        text = (f"{d['author']['name']}{' (a visitor)' if d['author']['guest'] else ''} started a discussion "
                f"in {DISCUSS_CATEGORIES[d['category']][0]}:\n\n  {d['title']}\n\n"
                f"{self.site}/discuss/?d={d['id']}\n")

        def send():
            for a in sorted(self.store.admins):
                try:
                    self.mailer.send(a, subject, text)
                except Exception as e:  # noqa: BLE001 -- a notice is best effort
                    sys.stdout.write("notify: %s: %s\n" % (type(e).__name__, e))
                    sys.stdout.flush()
        threading.Thread(target=send, daemon=True).start()

    def leaderboard_grant(self, req):
        """The signed-in person, vouched for to the official leaderboard for five minutes: to allow one
        workspace's sign-in code (purpose "link"), to see and revoke their keys ("manage"), or to claim
        and submit Goal 3 tasks from the browser ("tasks", docs/goal3-tasks.md)."""
        u = req.require_user()
        b = req.json()
        purpose, code = b.get("purpose"), b.get("code")
        if purpose not in ("link", "manage", "tasks"):
            raise HttpError(400, "purpose must be link, manage or tasks")
        if purpose == "link":
            if not isinstance(code, str) or not re.fullmatch(r"[A-Z0-9]{4}-[A-Z0-9]{4}", code):
                raise HttpError(400, "a sign-in code looks like ABCD-EFGH")
        else:
            code = None
        secret = os.environ.get("QCCD_ACCOUNT_SECRET", "")
        if len(secret) < 32:
            raise HttpError(503, "signing in to the leaderboard is not set up on this server yet")
        return 200, {"grant": sign_grant(secret, u, purpose, code), "user": {"name": u["name"]}}, []

    def admin(self, req):
        u = req.require_user()
        if not self.store.is_admin(u):
            raise HttpError(403, "admins only")
        return u

    def admin_threads(self, req):
        self.admin(req)
        return 200, {"threads": self.store.all_threads()}, []

    def admin_people(self, req):
        """Who is in, and who has been asked in: the one screen the admin manages."""
        self.admin(req)
        return 200, {"users": self.store.users(), "invites": self.store.invites(),
                     "mail": self.mailer.ready(), "site": self.site}, []

    def link_for(self, token: str) -> str:
        return f"{self.site}/?invite={token}"

    def admin_invite(self, req):
        """Names an address, and mails it the link.  A relay that refuses is not a failed
        invitation: it is made either way, and the answer carries the link to copy."""
        u = self.admin(req)
        b = req.json()
        email = norm_email(b.get("email"))
        name = norm_name(b.get("name")) if str(b.get("name") or "").strip() else ""
        note = norm_note(b.get("note"))
        inv, token = self.store.create_invite(u, email, name, note)
        link = self.link_for(token)
        sent, why = False, None
        if b.get("send", True):
            subject, body = invite_mail(self.site, link, u["name"], inv["expires"], note)
            try:
                self.mailer.send(email, subject, body, reply_to=u["email"])
                self.store.mark_sent(inv["id"])
                sent, inv["sent"] = True, time.time()
            except HttpError as e:
                why = e.message
        return 200, {"invite": inv, "link": link, "sent": sent, "mail_error": why}, []

    def admin_invite_delete(self, req, iid):
        self.admin(req)
        self.store.revoke_invite(int(iid))
        return 200, {"ok": True}, []

    def admin_access(self, req, uid):
        me = self.admin(req)
        allow = req.json().get("allow")
        if not isinstance(allow, bool):
            raise HttpError(400, "allow must be true or false")
        if int(uid) == me["id"] and not allow:
            raise HttpError(403, "you cannot close your own account")
        return 200, {"user": self.store.set_access(int(uid), allow)}, []

    def cookie(self, token: str, clear: bool = False) -> tuple[str, str]:
        parts = [f"{COOKIE}={token}", "Path=/", "HttpOnly", "SameSite=Lax",
                 "Max-Age=0" if clear else f"Max-Age={SESSION_DAYS * 86400}"]
        if self.secure:
            parts.append("Secure")
        return "Set-Cookie", "; ".join(parts)


class Request:
    """What one handler sees: the parsed cookie, the user it names, the query, the body."""

    def __init__(self, h: "Handler", app: App):
        self.h, self.app = h, app
        u = urlsplit(h.path)
        self.path, self.query = u.path, parse_qs(u.query)
        self.token = None
        raw = h.headers.get("Cookie")
        if raw:
            try:
                c = http.cookies.SimpleCookie()
                c.load(raw)
                if COOKIE in c:
                    self.token = c[COOKIE].value or None
            except http.cookies.CookieError:
                pass
        self.user = app.store.user_of(self.token)
        self.ip = h.client_address[0]
        if app.proxied:
            self.ip = (h.headers.get("X-Real-IP") or (h.headers.get("X-Forwarded-For") or "").split(",")[0].strip() or self.ip)
        self._body = None
        self.raw = b""

    def require_user(self):
        if self.user is None:
            raise HttpError(401, "sign in first")
        return self.user

    def read_body(self) -> None:
        """Reads the whole body up front (or refuses it), so a refusal raised before a
        handler looked at it never leaves unread bytes on a keep-alive connection."""
        n = int(self.h.headers.get("Content-Length") or 0)
        if n > self.app.body_limit(self.path):
            # a body a little too large is read and dropped, so the refusal reaches a sender that is
            # still writing; one far too large is not read at all, and the connection ends with it
            if n <= 8 * MAX_IMAGE:
                left = n
                while left > 0:
                    got = self.h.rfile.read(min(left, 65536))
                    if not got:
                        break
                    left -= len(got)
            else:
                self.h.close_connection = True
            raise HttpError(413, "the request is too large")
        self.raw = self.h.rfile.read(n) if n > 0 else b""

    def json(self) -> dict:
        if self._body is None:
            if not self.raw:
                self._body = {}
            else:
                ctype = (self.h.headers.get("Content-Type") or "").split(";")[0].strip().lower()
                if ctype != "application/json":
                    raise HttpError(400, "send JSON")
                try:
                    self._body = json.loads(self.raw.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    raise HttpError(400, "malformed JSON")
                if not isinstance(self._body, dict):
                    raise HttpError(400, "send a JSON object")
        return self._body


class Handler(BaseHTTPRequestHandler):
    app: App = None  # set by serve()
    protocol_version = "HTTP/1.1"
    server_version = "qccd-comments/1"
    sys_version = ""

    def log_message(self, fmt, *args):  # one compact line, no bodies
        sys.stdout.write("%s %s\n" % (self.address_string(), fmt % args))
        sys.stdout.flush()

    def do_GET(self):
        self.dispatch("GET")

    def do_POST(self):
        self.dispatch("POST")

    def do_DELETE(self):
        self.dispatch("DELETE")

    def do_OPTIONS(self):
        self.reply(204, None, [("Allow", "GET, POST, DELETE, OPTIONS")])

    def same_site(self) -> bool:
        """A browser sends Origin (or Referer) with every fetch that could carry the
        cookie; it must name this host.  A client that sends neither is not a browser
        acting on a stranger's cookie."""
        host = (self.headers.get("Host") or "").lower()
        origin = self.headers.get("Origin") or self.headers.get("Referer")
        if not origin:
            return True
        return urlsplit(origin).netloc.lower() == host

    def dispatch(self, method: str):
        try:
            req = Request(self, self.app)
            if method != "GET":
                req.read_body()
                if not self.same_site():
                    raise HttpError(403, "cross-site request refused")
            for m, rx, fn in self.app.routes:
                g = rx.match(req.path)
                if g and m == method:
                    status, body, extra = fn(req, *g.groups())
                    return self.reply(status, body, extra)
            if any(rx.match(req.path) for _, rx, _ in self.app.routes):
                raise HttpError(405, "method not allowed")
            raise HttpError(404, "no such endpoint")
        except HttpError as e:
            self.reply(e.status, {"error": e.message}, [])
        except Exception as e:  # noqa: BLE001 -- the server must not die on one request
            sys.stdout.write("error: %s: %s\n" % (type(e).__name__, e))
            sys.stdout.flush()
            self.reply(500, {"error": "server error"}, [])

    def reply(self, status: int, body, extra):
        raw = isinstance(body, (bytes, bytearray))             # a file: its handler names the type and the caching
        data = bytes(body) if raw else b"" if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        if not raw:
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in extra:
            self.send_header(k, v)
        self.end_headers()
        if data:
            self.wfile.write(data)


def serve(db: str, host: str, port: int, admins: set[str], secure: bool, proxied: bool,
          site: str = DEFAULT_SITE, mailer: Mailer | None = None,
          discuss: str = "members", discuss_notify: bool = False, store_mb: int = STORE_MB) -> None:
    Handler.app = App(Store(db, admins), secure=secure, proxied=proxied, site=site, mailer=mailer,
                      discuss=discuss, discuss_notify=discuss_notify, store_mb=store_mb)
    srv = ThreadingHTTPServer((host, port), Handler)
    srv.daemon_threads = True
    app = Handler.app
    print(f"qccd comments api on http://{host}:{srv.server_address[1]}/api/  db={db}  "
          f"admins={sorted(app.store.admins)}  site={app.site}  discussions written by {app.discuss}  "
          f"mail={app.mailer.host + ':' + str(app.mailer.port) if app.mailer.ready() else 'off (links are copied by hand)'}",
          flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()


# ------------------------------------------------------------------------- command line

def add_mail_args(ap) -> None:
    """The relay, for the two commands that can send: the password comes from a file or
    the environment, so it is never an argument `ps` could show."""
    ap.add_argument("--site", default=os.environ.get("QCCD_SITE_URL", DEFAULT_SITE),
                    help="the site an invitation link points at")
    ap.add_argument("--smtp-host", default=os.environ.get("QCCD_SMTP_HOST", ""))
    ap.add_argument("--smtp-port", type=int, default=int(os.environ.get("QCCD_SMTP_PORT", "587")))
    ap.add_argument("--smtp-user", default=os.environ.get("QCCD_SMTP_USER", ""))
    ap.add_argument("--smtp-password-file", default=os.environ.get("QCCD_SMTP_PASSWORD_FILE", ""),
                    help="a file holding the relay password; QCCD_SMTP_PASSWORD is read too")
    ap.add_argument("--mail-from", default=os.environ.get("QCCD_MAIL_FROM", ""),
                    help="the From: address (the SMTP user by default)")
    ap.add_argument("--smtp-mode", choices=("starttls", "ssl", "plain"),
                    default=os.environ.get("QCCD_SMTP_MODE", "starttls"))


def mailer_from(a) -> Mailer:
    pw = os.environ.get("QCCD_SMTP_PASSWORD", "")
    if a.smtp_password_file:
        with open(a.smtp_password_file, encoding="utf-8") as f:
            pw = f.read().strip()
    return Mailer(a.smtp_host, a.smtp_port, a.smtp_user, pw, a.mail_from, a.smtp_mode)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve", help="run the API")
    s.add_argument("--db", required=True)
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("--port", type=int, default=8200)
    s.add_argument("--admins", default=os.environ.get("QCCD_ADMINS", ""), help="comma-separated admin emails")
    s.add_argument("--secure", action="store_true", help="mark the session cookie Secure (behind HTTPS)")
    s.add_argument("--proxied", action="store_true", help="trust X-Real-IP / X-Forwarded-For (behind nginx)")
    s.add_argument("--discuss", choices=("members", "anyone"), default=os.environ.get("QCCD_DISCUSS", "members"),
                   help="who may write a discussion: a signed-in account (the default), or a visitor too")
    s.add_argument("--discuss-notify", action="store_true",
                   help="mail the admins when a discussion is started (through the relay)")
    s.add_argument("--discuss-store-mb", type=int, default=STORE_MB,
                   help="how much the figures and designs of all discussions may take together")
    add_mail_args(s)
    p = sub.add_parser("passwd", help="set an account's password, creating the account if needed")
    p.add_argument("--db", required=True)
    p.add_argument("email")
    p.add_argument("--name")
    p.add_argument("--password", help="otherwise read from stdin or asked for")
    i = sub.add_parser("invite", help="invite one email address; prints the link")
    i.add_argument("--db", required=True)
    i.add_argument("email")
    i.add_argument("--name", help="the name the invitation is addressed to")
    i.add_argument("--note", help="a line of your own in the message")
    i.add_argument("--inviter", default="The site admin", help="who the message comes from")
    i.add_argument("--send", action="store_true", help="also mail the link through the relay")
    add_mail_args(i)
    x = sub.add_parser("access", help="open or close one account")
    x.add_argument("--db", required=True)
    x.add_argument("email")
    g = x.add_mutually_exclusive_group(required=True)
    g.add_argument("--allow", dest="allow", action="store_true")
    g.add_argument("--revoke", dest="allow", action="store_false")
    gr = sub.add_parser("grant", help="give one account a permission, or take it back")
    gr.add_argument("--db", required=True)
    gr.add_argument("email")
    gr.add_argument("perm", choices=sorted(PERMS))
    gr.add_argument("--revoke", dest="allow", action="store_false")
    gs = sub.add_parser("grants", help="who has been given which permission")
    gs.add_argument("--db", required=True)
    u = sub.add_parser("users", help="list the accounts")
    u.add_argument("--db", required=True)
    v = sub.add_parser("invites", help="list the invitations")
    v.add_argument("--db", required=True)
    t = sub.add_parser("threads", help="list every thread")
    t.add_argument("--db", required=True)
    ds = sub.add_parser("discussions", help="list the discussions, or delete one")
    ds.add_argument("--db", required=True)
    ds.add_argument("--delete", type=int, metavar="ID", help="delete this discussion and its replies")
    r = sub.add_parser("progress", help="who has done which lessons of the course")
    r.add_argument("--db", required=True)
    r.add_argument("email", nargs="?", help="one reader's lessons, one per line")
    a = ap.parse_args(argv)
    try:
        return dispatch(a)
    except HttpError as e:
        print(f"error: {e.message}", file=sys.stderr)
        return 1


def dispatch(a) -> int:
    if a.cmd == "serve":
        serve(a.db, a.host, a.port, set(a.admins.split(",")), a.secure, a.proxied,
              site=a.site, mailer=mailer_from(a), discuss=a.discuss, discuss_notify=a.discuss_notify,
              store_mb=a.discuss_store_mb)
        return 0
    if a.cmd == "passwd":
        pw = a.password
        if pw is None:
            pw = sys.stdin.readline().rstrip("\r\n") if not sys.stdin.isatty() else getpass.getpass("new password: ")
        norm_password(pw)
        user = Store(a.db, set()).set_password(norm_email(a.email), pw, a.name)
        print(f"password set for {user['email']} ({user['name']})")
        return 0
    store = Store(a.db, set())
    if a.cmd == "invite":
        email = norm_email(a.email)
        inv, token = store.create_invite(None, email, norm_name(a.name) if a.name else "", norm_note(a.note))
        link = f"{a.site.rstrip('/')}/?invite={token}"
        if a.send:
            subject, body = invite_mail(a.site, link, a.inviter, inv["expires"], inv["note"])
            mailer_from(a).send(email, subject, body)
            store.mark_sent(inv["id"])
            print(f"mailed to {email}")
        print(link)
        return 0
    if a.cmd == "access":
        email = norm_email(a.email)
        with store.connect() as c:
            row = c.execute("SELECT * FROM users WHERE email=?", (email,)).fetchone()
        if row is None:
            print(f"no account for {email}", file=sys.stderr)
            return 1
        user = store.set_access(row["id"], a.allow)
        print(f"{user['email']} is now {'open' if user['access'] else 'closed'}")
        return 0
    if a.cmd == "grant":
        try:
            g = store.set_grant(norm_email(a.email), a.perm, a.allow)
        except HttpError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        print(f"{g['email']} ({g['name']}) now has: {', '.join(g['perms']) or 'no permission'}")
        return 0
    if a.cmd == "grants":
        for g in store.grants():
            print(f"{g['perm']:12s} {g['email']:40s} {g['name']}")
        return 0
    if a.cmd == "users":
        for x in store.users():
            print(f"{x['id']:4d}  {x['email']:40s} {'open  ' if x['access'] else 'CLOSED'}  {x['name']}")
        return 0
    if a.cmd == "invites":
        for inv in store.invites():
            state = ("accepted" if inv["accepted"] else "expired" if inv["expired"]
                     else "sent" if inv["sent"] else "not sent")
            print(f"{inv['id']:4d}  {inv['email']:40s} {state:9s} {inv['name']}")
        return 0
    if a.cmd == "threads":
        for th in store.all_threads(10000):
            first = th["comments"][0]["text"] if th["comments"] else ""
            print(f"{th['id']:4d}  {th['page']:40s} {th['user']['name']:20s} {len(th['comments'])} msg  {first[:60]!r}")
        return 0
    if a.cmd == "discussions":
        if a.delete is not None:
            with store.lock, store.connect() as c:
                n = c.execute("DELETE FROM discussions WHERE id=?", (a.delete,)).rowcount
            print(f"deleted discussion {a.delete}" if n else f"no discussion {a.delete}", file=sys.stdout if n else sys.stderr)
            return 0 if n else 1
        rows, offset = [], 0
        while True:
            got = store.discussions(offset=offset)["discussions"]
            rows += got
            offset += len(got)
            if len(got) < PAGE_SIZE:
                break
        for d in sorted(rows, key=lambda d: d["id"]):
            who = d["author"]["name"] + (" (visitor)" if d["author"]["guest"] else "")
            print(f"{d['id']:4d}  {d['category']:12s} {who:24s} {d['n_replies']:3d} replies  {d['title'][:70]!r}")
        print(f"files: {store.stored_bytes() / 1e6:.1f} MB")
        return 0
    if a.cmd == "progress":
        stamp = lambda t: time.strftime("%Y-%m-%d %H:%M", time.gmtime(t)) if t else "-"
        if a.email:
            email = norm_email(a.email)
            with store.connect() as c:
                row = c.execute("SELECT id FROM users WHERE email=?", (email,)).fetchone()
            if row is None:
                print(f"no account for {email}", file=sys.stderr)
                return 1
            p = store.progress(row["id"])
            for lesson, n in p["stars"].items():
                print(f"{lesson:4s} {'*' * n:3s}  first done {stamp(p['done'][lesson])}")
            return 0
        for x in store.learners():
            print(f"{x['id']:4d}  {x['email']:40s} {x['lessons']:3d} lessons {x['stars']:3d} stars  {stamp(x['updated'])}  {x['name']}")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
