# The one process behind qccd.academy

The site is static files under `/var/www/qccd.academy` (see `docs/WEBSITE_PLAN.md` §10).
Accounts, comments and the discussions of the Discuss page are the one thing that cannot be static: `../comments_api.py`, a
standard-library Python server on `127.0.0.1:8200`, proxied by nginx at `/api/`, storing
users, sessions, threads, discussions and the figures they hold in SQLite.  This directory holds what the server needs.

| file | goes to | does |
|---|---|---|
| `../comments_api.py` | `/home/qccd/comments_api.py` | the API; `python3 comments_api.py --help` |
| `qccd-comments.service` | `/etc/systemd/system/` | runs it as user `qccd`, database `/var/lib/qccd/comments.db` |
| `nginx-api.conf` | `/etc/nginx/snippets/qccd-api.conf` | `include snippets/qccd-api.conf;` inside the HTTPS server block of `sites-available/qccd.academy` |
| `mail.env.example` | `/etc/qccd/mail.env` | the SMTP relay the invitation mail goes out through (optional) |
| `nginx-rsa-pages.conf` | `/etc/nginx/snippets/qccd-rsa-pages.conf` | sends every address of the Shor and RSA-2048 pages, removed 2026-12-16, to the Break Crypto page, and the two other full-stack runs to Architecture Design |

First install, as root on the droplet:

```sh
install -d -o qccd -g qccd -m 750 /var/lib/qccd
install -o qccd -g qccd -m 644 comments_api.py /home/qccd/comments_api.py
cp qccd-comments.service /etc/systemd/system/ && systemctl daemon-reload
cp nginx-api.conf /etc/nginx/snippets/qccd-api.conf   # then add the include line and: nginx -t && systemctl reload nginx
install -d -m 755 /etc/qccd && install -o root -g qccd -m 640 mail.env.example /etc/qccd/mail.env   # optional; edit it, see below
systemctl enable --now qccd-comments
echo 'qccd ALL=(root) NOPASSWD: /bin/systemctl restart qccd-comments' > /etc/sudoers.d/qccd-comments && chmod 440 /etc/sudoers.d/qccd-comments
curl -s https://qccd.academy/api/health        # {"ok":true}
```

The admin is whoever `--admins` in the unit names; the account itself is made (and its
password set or reset) from the command line, never by registering, so nobody else can
claim the address:

```sh
sudo -u qccd python3 /home/qccd/comments_api.py passwd --db /var/lib/qccd/comments.db yezhuoyang@cs.ucla.edu --name "John Zhuoyang Ye"
sudo -u qccd python3 /home/qccd/comments_api.py users   --db /var/lib/qccd/comments.db
sudo -u qccd python3 /home/qccd/comments_api.py threads --db /var/lib/qccd/comments.db
```

`passwd` also resets any reader's forgotten password.

## Who gets in

The site is by invitation: an account exists only because an admin named its address and
somebody followed the link that was mailed to it.  Everything below is on the *Readers and
invitations* screen in the admin's own menu on any page -- type an address, press
**Invite**, and the message goes out -- and the same things are on the command line when
the panel is not to hand:

```sh
sudo -u qccd python3 /home/qccd/comments_api.py invite  --db /var/lib/qccd/comments.db someone@university.edu --name "Their Name" --send
sudo -u qccd python3 /home/qccd/comments_api.py invites --db /var/lib/qccd/comments.db
sudo -u qccd python3 /home/qccd/comments_api.py access  --db /var/lib/qccd/comments.db someone@university.edu --revoke   # and --allow
```

An invitation is one link, good for 14 days and for one account, at the address it names;
inviting the same address again replaces it, and an unused one can be withdrawn.
Revoking an account signs it out on the spot.  The readers who registered before any of
this existed keep their accounts: `users` lists them, `access --revoke` closes any that
should not be there.

`invite --send` and the panel both need `/etc/qccd/mail.env`; see `mail.env.example` for
Gmail (an app password) or a transactional relay.  Without it the invitation is still
made and the panel shows the link to send by hand -- it is the mail that is optional, not
the invitation.  Check the relay end to end by inviting yourself at another address.

## Who reads what

Three readers: a visitor (nobody signed in), a member (any signed-in account), and a member
granted a named permission. `../access.py` says what each is refused; this is how it is held.

| file | goes to | does |
|---|---|---|
| `nginx-access.conf` | `/etc/nginx/snippets/qccd-access.conf` | `include snippets/qccd-access.conf;` FIRST among the includes of the HTTPS server block. nginx asks `/api/authz` before it serves a guarded path (`auth_request`) |

- **For members:** the 3-D stage's two files (`/static/3d/`), so a visitor's page shows no 3D
  switch; the Goal pages (`/board/goal1/`, `/board/goal3/`); and the Leaderboard's index with
  its Goal sections (a visitor gets `board/index.public.html`).
- **For the permission `hamsim`:** `/hamsim/m/`, the unpublished co-designs of Fault-tolerant
  Hamiltonian Simulation, and the full form of that section's index (everybody else gets
  `hamsim/index.public.html`).
- **For the permission `layers`:** `/layers/`, which holds everything compiled onto a machine
  built in layers: the pages, and the BB board with its unpublished entries. A board entry
  marked `"restricted": "layers"` in its catalogue is on no public page.

A permission is given to one account at a time, by hand, and being an admin gives none:

```sh
sudo -u qccd python3 /home/qccd/comments_api.py grant  --db /var/lib/qccd/comments.db someone@university.edu layers
sudo -u qccd python3 /home/qccd/comments_api.py grant  --db /var/lib/qccd/comments.db someone@university.edu layers --revoke
sudo -u qccd python3 /home/qccd/comments_api.py grants --db /var/lib/qccd/comments.db
```

It takes effect on the reader's next request. A guarded page fails closed: if the accounts
service is down, nginx answers 500 and sends nothing.

**The file nginx loads is `/etc/nginx/sites-enabled/qccd.academy`**, a file of its own on the
droplet, not a link to `sites-available`: an include added to the other one does nothing.

What this does not hide: the code of a public page. Every Studio page loads the engine, which
reads a machine built in layers, and the hidden 3D switch; only the files that draw in 3-D, and
the pages above, are kept back. And the repository is public.

## Discussions

The Discuss page (`../discuss.py`) is static; what is written on it is kept by the same service.
Anybody reads. Who writes is the unit's `--discuss`:

| flag | who starts a discussion and replies |
|---|---|
| `--discuss anyone` (the unit as shipped) | anybody: a visitor gives a name, and the browser keeps a key that lets them edit and delete what they wrote |
| `--discuss members` (the default without the flag) | signed-in readers only |

A visitor is slowed per address far sooner than a member (a few posts in ten minutes, a few
dozen a day), a form filled in by a script is refused, and with `--discuss-notify` each new
discussion is mailed to the admins. An admin deletes, pins and closes from the page, signed in,
or from the command line:

```sh
sudo -u qccd python3 /home/qccd/comments_api.py discussions --db /var/lib/qccd/comments.db
sudo -u qccd python3 /home/qccd/comments_api.py discussions --db /var/lib/qccd/comments.db --delete 12
```

A post is Markdown and stays text: the page builds what it shows from a parse tree, never from
markup. A figure is a PNG, JPEG, GIF or WebP of at most 2 MiB (what it is comes from its bytes;
an SVG is refused), a design is the Studio's own snapshot of at most 512 KiB; both live in the
database, are served under a policy that runs nothing, and together take at most
`--discuss-store-mb` (300). A file no post names is dropped two weeks after it was uploaded.
`nginx-api.conf` lets an upload through (`/api/discuss/upload`, 3 MB) and lets a file keep the
service's own cache header (`/api/discuss/file/`): **install the new snippet and reload nginx
when the service is updated**, or figures are refused at 128 k.

Equations are drawn by KaTeX, which the build copies to `static/katex/<version>/`: the page
asks no other site for anything.

A design a writer uploads is somebody else's file to whoever reads the post. The Design page
that plays it is framed sandboxed, apart from the reader's session, and is handed the design in
a message; the listener for that message is part of `studio.html`, so **`studio.html` is
deployed together with `discuss/`**.

## Putting a page live

By hand, and only the pages that changed. `.github/workflows/site.yml` builds the site and
checks it on every pull request, and never reaches the server.

**Never copy a whole build over the site, and never with `rsync --delete`.** The Goal 3 point
pages and the Lean lesson engine are on the server but not in a build, so `--delete` erases
them; and for some pages (BB144's boards) the live copy is a different, better-checked compile
than the one a build writes. Build to a fresh folder, compare each page you mean to replace with
the live one, keep a copy of what you replace, and upload only those files. Build the Distributed
Computation pages where QCCDCert is installed: without it the build leaves out the studies that run
it, and names them.

```sh
python -m qccd site -o out/site-deploy
tar czf - -C out/site-deploy <changed paths> | ssh qccd@qccd.academy 'tar xzf - -C /var/www/qccd.academy'
```

Every page links the same files for the bar, the search, the comment layer and the page style
(`static/site/`), for the Studio (`static/studio/`) and for the gadget pages' viewer
(`static/gadget/`). Upload those folders first, then the pages. A change to the bar, the search index,
the comments, the Studio or the viewer is those files alone: no page needs to go up again.

`comments_api.py` is copied to `/home/qccd/` and the unit restarted through that one sudo rule.
The database is never touched by a deploy; back it up with
`sqlite3 /var/lib/qccd/comments.db ".backup /root/comments-$(date +%F).db"`.
