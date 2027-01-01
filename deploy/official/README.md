# Official submission service: deployment

The API, a queue worker and a grader with no network, as one image run in three roles.

| file | what it is |
|---|---|
| `Dockerfile` | the image: the OCaml compiler, the Lean checker built without Mathlib, the Python runtime |
| `docker-compose.prod.yml` | **production** on the qccd.academy droplet (SQLite, memory caps) |
| `docker-compose.yml` | a local development stack with PostgreSQL (the PostgreSQL path has never run) |
| `nginx-qccd-official.conf` | the nginx snippet that serves `/official/` on qccd.academy |
| `smoke_test.py` | operator check: one private submission, graded by the server, compared with a local grade |

## Production: https://qccd.academy/official/

It lives in `/opt/qccd-official/` on the droplet (qccd.academy). That directory holds
`docker-compose.prod.yml`, `.env` (`QCCD_OFFICIAL_TAG=<commit>`) and `VERSION` (the commit,
the image id and the date). nginx serves `https://qccd.academy/official/v1/…` through
`/etc/nginx/snippets/qccd-official.conf`, which the site's HTTPS block includes. The api
listens on 127.0.0.1:8300 only. It is JSON, except an entry's studio page (HTML) and its
bundle (zip):

| endpoint | who |
|---|---|
| `GET /official/v1/health`, `/v1/tasks`, `/v1/leaderboard/<task>` (each row: `by`, every metric, the LER interval) | anyone |
| `GET /official/v1/submissions/<id>` and `/report` | anyone for public submissions; the uploader (or any key of the same person) for private ones |
| `GET /official/v1/submissions/<id>/page`, `/files/<name>`, `/bundle.zip` | the same: the studio page the grader drew from the graded bundle (drawn on first request for an entry graded before pages existed, into `artifacts/pages/`), one bundle file, the whole archive |
| `POST /official/v1/submissions` | an uploader token (`add-uploader`) or a person's key (below); fails closed without one |
| `POST /official/v1/links`, `GET /v1/links/<code>`, `POST /v1/links/<code>/token` | a workspace signing in (the code, then its key, once) |
| `POST /official/v1/links/<code>/approve` / `deny` | the site's `/connect/` page, with a grant from the accounts service |
| `GET /official/v1/me`, `POST /v1/keys/self/revoke`, `GET /v1/submissions` | a key: who it is, sign out, what that person submitted |
| `POST /official/v1/account/keys`, `/account/keys/<id>/revoke` | the site's `/connect/` page: the person's keys, with a `manage` grant |

**Signing in with a site account** (`qccd/official/accounts.py`, docs/workspace.md "The official
leaderboard"). A person's workspace gets a key that submits in their name; the leaderboard shows
that name (`by`). The site's accounts service (`qccd-comments`) vouches for the person with a
5-minute grant, HMAC-signed under a secret that it and this service share, and nothing else. One-time
setup, as root on the droplet:

```bash
umask 077; mkdir -p /etc/qccd
S=$(python3 -c 'import secrets; print(secrets.token_urlsafe(48))')
printf 'QCCD_ACCOUNT_SECRET=%s\n' "$S" > /etc/qccd/account.env
chgrp qccd /etc/qccd/account.env; chmod 640 /etc/qccd/account.env
# the accounts service reads it: add under [Service] in /etc/systemd/system/qccd-comments.service
#   EnvironmentFile=-/etc/qccd/account.env
systemctl daemon-reload && systemctl restart qccd-comments
# this service reads it from .env beside docker-compose.prod.yml
cd /opt/qccd-official && printf 'QCCD_ACCOUNT_SECRET=%s\n' "$S" >> .env && chmod 600 .env
docker compose -f docker-compose.prod.yml up -d api
unset S
```

Without it, `approve` answers 503 ("not set up") and the site's grant route answers 503; uploads with
maintainer tokens are unaffected. Rotating the secret only invalidates grants in flight (they last
five minutes); keys already handed out keep working, since they are checked by their hash here.

From a workspace, a person publishes an approved local submission with:

```bash
qccd publish --submission <sub_id>          # review + approve at a terminal (types the digest)
qccd publish --approval <ap_id> --server https://qccd.academy/official
```

The upload token comes from `QCCD_UPLOAD_TOKEN` or from `~/.qccd/credentials.json`
(`{"https://qccd.academy/official": "<token>"}`).

**Updating it.** Nothing is compiled on the server. It has 2 vCPUs and about 4 GB of memory,
and it also serves other sites.

```bash
git archive <commit> -- qccd arch Compiler/bridge Compiler/ocaml Compiler/lean/QCCDC/Cert \
    Compiler/lean/Main.lean Compiler/lean/lean-toolchain deploy/official | tar -x -C build/
docker build -f build/deploy/official/Dockerfile -t qccd-official:<commit> build/
docker save qccd-official:<commit> | gzip -1 | ssh root@qccd.academy 'gunzip | docker load'
ssh root@qccd.academy 'cd /opt/qccd-official && sed -i "s/^QCCD_OFFICIAL_TAG=.*/QCCD_OFFICIAL_TAG=<commit>/" .env \
    && docker compose -f docker-compose.prod.yml up -d'
python deploy/official/smoke_test.py https://qccd.academy/official --token-file <file>
# a heavy board too: upload an existing graded local submission, privately
python deploy/official/smoke_test.py https://qccd.academy/official --token-file <file> \
    --workspace <workspace> --submission <sub_id> --timeout 3000
```

A first build takes about 15 minutes, most of it compiling stim, which has no Linux wheel
for CPython 3.14. After that only the `COPY qccd/` layer changes. Rehearse locally first:
`docker compose -p rehearsal -f deploy/official/docker-compose.prod.yml up -d`, then run
`smoke_test.py` against `http://127.0.0.1:8300` (and `down -v` the rehearsal afterwards).
The server grades every release in the image's `qccd/workspace/releases/`; a new board is a
new release there and a new image, nothing else.

**Operating it** (on the droplet, in `/opt/qccd-official`):

```bash
docker compose -f docker-compose.prod.yml ps | logs --tail 50 grader
docker compose -f docker-compose.prod.yml run --rm -T api python -m qccd.official.service add-uploader <name> [--quota N]
docker compose -f docker-compose.prod.yml run --rm -T api python -m qccd.official.service regrade ghz4@1
```

`add-uploader` prints the new token once. Deliver it privately.

A new studio template (a change to `qccd/viz/render.py`'s page or the JS it stamps) changes the
page every entry opens. Draw them all again from the stored archives, without grading again (a
regrade samples every logical error rate again, 25-45 min per BB entry), as a one-off container with
the grader's memory:

```bash
docker run --rm -m 1g --network none -e HOME=/tmp -e QCCD_GRADER_MEM_MB=4096 \
  -e QCCD_OFFICIAL_DB=sqlite:////data/official.db -e QCCD_OFFICIAL_ARTIFACTS=/artifacts \
  -v qccd-official_data:/data -v qccd-official_artifacts:/artifacts \
  qccd-official:<tag> python -m qccd.official.worker redraw [--task <release>]
```

A bundle uploaded before `c230f11` carries the submitter's checkout path in its programs' provenance.
`thin-provenance` lists the stored bundles it would rewrite the way a bundle is written today;
`--apply` stores them, points each submission at its new bundle and queues it to be graded again.
Run it the same way, after the queue is empty and no redraw is running (`--apply` deletes the
old archives):

```bash
docker run --rm -m 1g --network none -e HOME=/tmp \
  -e QCCD_OFFICIAL_DB=sqlite:////data/official.db -e QCCD_OFFICIAL_ARTIFACTS=/artifacts \
  -v qccd-official_data:/data -v qccd-official_artifacts:/artifacts \
  qccd-official:<tag> python -m qccd.official.service thin-provenance [--apply]
```

**Rolling back.** Set `.env` to the previous tag and `up -d`. To take the service down
completely: `docker compose -f docker-compose.prod.yml down` (volumes survive), then remove
the `include snippets/qccd-official.conf;` line and `nginx -t && systemctl reload nginx`.
The site file as it was before the include was added is
`/root/qccd.academy.nginx.bak-20260923-000848`.

**Image `bfd7f8c` and campaign `goal3-repro@1`** 2026-12-26, on the maintainer's word (2026-12-25: published experiments
reproduced on the Goal 3 page, "everyone should see the reproduction result"). The image, 05:21 UTC: a campaign of kind
`reproduction` may hold recorded rows (rates one person sampled on one computer, nobody claims them) and the service knows
the noise model `ionq-chain-noise@1`. Derived from `qccd-official:529537e` on the droplet, COPY of
`qccd/official/campaigns.py`, `qccd/qec/noise.py` and `qccd/evalset/library/ionq-chain-noise@1.eval` at `bfd7f8ce`. The
campaign, 05:23 UTC, loaded once: 32 recorded rows and no case, the eight codes of the 40-ion chain experiment (two memory
bases, under `ionq-chain-noise@1` and under `qccd-noise@9`), built by `goals/goal3/chain40/build.py` at `bfd7f8ce` (seed base
20261225, 1,000 bootstrap draws); manifest in `/opt/qccd-official/kits/goal3-repro@1/manifest.json` (file sha256
`bb9affb2...9ac09`, the service's `4c037d7d...65d3`). It is listed under `?kind=all` and `?kind=reproduction`, not by default,
and takes no claim. Rehearsal on a copy of the database (`/root/qccd-repro1/repro1.log`: old and new image say the same of
each of the 17 campaigns and their 20,128 cases; the manifest loads once; nothing to claim); after the switch the live
listing was compared again (`live-before.json`, `live-after.json`: the same) before the campaign went in. Database before
the switch and before the campaign: `/root/qccd-repro1/official-before-bfd7f8c.db`, `official-before-repro1.db`; to go back
to the image, `.env.bak-529537e` and `VERSION.bak-529537e` in `/opt/qccd-official`. A loaded campaign is not changed or
removed: a correction is `goal3-repro@2`, and this one closed.

**Site**, with it: `board/goal3/index.html` (the group "Reproduced experiments"), `board/goal3/tasks/index.html` (a
reproduction's recorded rows), the eight zips of `board/goal3/repro/goal3-repro@1/` (circuits, the sampling script, the
recorded counts; each the manifest's sha256) and `evaluation/ionq-chain-noise@1.eval`. Only these, no site-wide build; pages
rendered from the merge of `goal3-breakeven` into `compiler`. Backup of the two pages
`/root/qccd-site-backups/before-repro1-20261226.tgz`.

**Campaign `goal3-ladder-helios@1`** loaded 2026-12-25 00:49 UTC, on the maintainer's word (2026-12-24: "1. Yes 2. Yes", to
building Helios's runs without heat and to explaining on the study page what they measure). Ten cases that `goal3-ladder@5`
had left out because Helios's cooling rule HS7 failed: surface d=3 and d=5 and colour d=3, d=5 and d=7 on `helios98`, compiled
again with no transport heat (`cold_transport`) and with no heat at all (`no_heat`), both gate sets, judged by
`goals/goal3/helios-heat-study.rules`. It is a campaign of its own because a published one never changes; `goal3-ladder@5` stays
open beside it and the study page reads both. Built by `ladder_campaign.py build` at `a26245cb` (seed base 20261224); 20 kits
in `/opt/qccd-official/kits/goal3-ladder-helios@1/` (4 MB), hard-linked into the site's `board/goal3/kits/ladder/`. Same image,
nothing restarted. Rehearsal on a copy of the database, and the database before: `/root/qccd-helios1`
(`helios1.log`, `official-before-helios1.db`).

**Site**, with it: `board/goal3/index.html`, `board/goal3/tasks/index.html` and six files of `board/goal3/ladder/` (the campaign
list and the five codes). Backup `/root/qccd-site-backups/before-helios1-20261225.tgz`.

**Image `529537e`** 2026-12-22 18:19 UTC, on the maintainer's word ("make sure no memory are wasted"): the api, killed at
its 256 MB limit 13 times since 2026-12-18, reads the case a request is about instead of the whole campaign. Derived
from `qccd-official:a2e8ac1` on the droplet, COPY of `qccd/official/campaigns.py`, `db.py` and `service.py`. Its limit
went to 512 MB at 17:50 UTC (`docker update`, then `mem_limit`). Rehearsal `/root/qccd-mem` (old and new under those
limits on a copy of the database, the same requests): peak 255 -> 115 MB, a repeated reading of `goal3-ladder@5`
10.4 -> 0.2 s, 89 kits 26.5 -> 1.7 s. The setting `QCCD_TASK_MAX_OPEN_CLAIMS` is out of the compose file, and `.env` names
the new tag. After a start the first `GET /v1/campaigns?kind=all` takes about 40 s (every case of every campaign once) and
holds other requests meanwhile: ask for it right after a deploy, as `golive.sh` does. Database before:
`/root/qccd-529537e/official-before-529537e.db`; to go back, `*.bak-a2e8ac1` in `/opt/qccd-official`.

**No cap on open claims** 2026-12-22 16:10 UTC, on the maintainer's word ("Why there is a limit????", then "Yes do
both"): a contributor held 500 open claims of `goal3-ladder@5` (one forgotten batch) and was refused more. The api's
`environment` in `docker-compose.prod.yml` now sets `QCCD_TASK_MAX_OPEN_CLAIMS: "1000000"` and only the api was
recreated (`up -d --no-deps api`), on the same image `a2e8ac1`; the file before is
`docker-compose.prod.yml.bak-claimcap`. The code no longer has the cap at all; the next image drops the setting.

**Site** 2026-12-20 21:35 UTC: `board/goal3/index.html` and `board/goal3/tasks/index.html` again from `313fc7d0`, so that
only the version of a case's own decoder that the server pools (the one with the most shots) is labelled reference; another
version (PyMatching 2.3.1, from `goal3-ladder@3`, beside 2.4.0) is folded and marked not counted. Rendered on the live
pages' search index; the only change is this one. Backup `/root/qccd-site-backups/before-oldversions-20261220.tgz`.

**Campaign `goal3-ladder@5`** loaded 2026-12-20 20:11 UTC, on the maintainer's word (2026-12-19: "Then you should update!!", and
"Yes" to putting it live after a rehearsal on a copy of the database). The one-factor-off and shuttling-speed runs of
`goal3-paper@11`, under `qccd-noise@9` (as `qccd-noise-ladder@2`) and `qccd-physics@8`; they had stayed on
`goal3-ladder@4`'s `qccd-noise@6` while the main campaign moved on. Built by `ladder_campaign.py build` at
`db3b880a` (seed base 20261220): 3,553 cases, 2,133 with one factor off, 936 at another speed,
452 compiled again without heat and 32 logical. 6,138 kits in `/opt/qccd-official/kits/goal3-ladder@5/` (1812 MB),
hard-linked into the site's `board/goal3/kits/ladder/` in place of `@4`'s links; `@4`'s kits stay. Rehearsal and the
database before: `/root/qccd-ladder5` (`l5full.log`: the live image on a database copy, every kit's hash and circuits,
only logical circuits shared with an earlier campaign, every other campaign's statuses unchanged, a claim and a
Clifft result taken for a factor-off and a speed case of every code). `VERSION.bak-ladder4` is `VERSION` before the line.

**Site**, with it: `board/goal3/index.html`, `board/goal3/tasks/index.html`, `board/goal3/ladder/*.json` and the 234
point pages of `goal3-paper@11`'s cases. The site step of `goal3-paper@11` had not been run on 2026-12-18 (its BB72
pages were cut off at 25 of 32), so until now the study page and its point pages still named `qccd-noise@8`. Every
point page was checked for its end, the page stamp and "judged by qccd-noise@9"; the other 165 under
`board/goal3/p/`, of points no page links to, are as they were. Backup
`/root/qccd-site-backups/before-ladder5-20261220.tgz`.

**Campaign `goal3-paper@11`** loaded 2026-12-18 17:54 UTC and `goal3-paper@10` closed (225 finished, 6 unfinished).
234 cases: `@10`'s 231 and the three Helios cases left out of `@6` to `@10`, every point compiled again on
`qccd-physics@8` under releases 7 (BB72: 8) at `921a43ce` (seed base 20261219), served by `qccd-official:a2e8ac1`.
The full record is `/opt/qccd-official/VERSION`; the rehearsal is in `/root/qccd-paper11`.

**Site** 2026-12-17 21:20 UTC: the same 231 point pages of `goal3-paper@10`'s cases drawn again from `b7f9559e`, at
page stamp `8cb5735927881310`, so that their Noise mode follows each ion's leak (the chance it is leaked now, a
repump and a leaked ion's partner told apart from an error, and a leak lane under the timeline). Same programs, same
machines, same model: each lede still says "judged by qccd-noise@8"; only the inlined page code changed, and the sizes in
`goals/goal3/pages.json` with it. Every path checked to exist on the site and every page checked for the stamp, the
model and the leak code before the install; installed `qccd:qccd 644`; the visitor still gets 401. The study page,
the Tasks page and the other 168 point pages are as they were. Backup
`/root/qccd-site-backups/before-noiseleak-20261217.tar` (236 MB).

**Site** 2026-12-17 15:35 UTC, with the campaign below: `board/goal3/index.html`, `board/goal3/tasks/index.html`
and the 231 point pages of `goal3-paper@10`'s cases, from `a219f930` and the commit that carries this record. The
study page names `qccd-noise@8` as the graded model, its noise table says what is sampled (a leak, by Clifft) and what
the decoder's prior folds into depolarization, its kit section names `circuit.clifft` and its codes are releases 6
(BB72: 7). The Tasks page says a leaking case needs Clifft on Python 3.12 or newer. Each point page is
`goals/goal3/pages.py` on the case's program and machine under the new model: its lede says "judged by
qccd-noise@8". Built with the live pages' search index against the live pages as they were (14 differences on the
study page and 3 on the Tasks page, all of them the model's name, the leakage rows, the kit text and the release ids;
both md5s checked on the droplet before the install); the noise campaign's files were not sent. Installed
`qccd:qccd 644`; the visitor still gets 401. The other 168 point pages under `board/goal3/p/`, of points no case of the
campaign names (the three Helios pages and the earlier sweeps' points), are as they were. Backup
`/root/qccd-site-backups/before-noise8-20261217.tar` (455 MB).

**Campaign `goal3-paper@10`** loaded 2026-12-17 12:22 UTC, on the same word, and `goal3-paper@9` closed. The same
231 cases and compiled programs as `goal3-paper@9`, in both gate sets, under releases 6 (BB72: 7) and `qccd-noise@8`:
`goals/goal3/campaign.py renoise` read each of `@9`'s kits, wrote its circuit again from the kit's own machine and
required the kit's bytes (462 of 462), then wrote `circuit.stim` (the decoder's prior) and `circuit.clifft` (what is
sampled) under the new model; `build` at `a219f930` made the 462 kits (seed base 20261218; a target of 400 logical
errors a case; shards of 100 errors sized by each case's pooled rate in `goal3-paper@9` where it had 10 or more,
else in `@7`, at most ten table shards, so from 10,000 to 1,000,000 shots). Nothing was compiled, priced or timed
again, and nothing was sampled. Kits in `/opt/qccd-official/kits/goal3-paper@10/` (497 MB, every SHA-256 checked
after the upload), hard-linked into the site's `board/goal3/kits/` in place of `@9`'s links (the same paths); `@9`'s
kits stay. At the close `goal3-paper@9` stood at 120 unfinished and 111 disputed of 231 cases, every one with shots,
and 16 claims without a result: a close refuses only new claims, so those results are still taken; its results and
rates stay readable. Rehearsal and the database before: `/root/qccd-paper10` (the live image `2e22655` on a database
copy, 62 checks: as for `@9`, and every gate set names its `circuit.clifft`, every kit holds the manifest's two
circuits and passes the grader's physics test under its release, and for one case of each code in each gate set a
Stim-sampled result and one of another `circuit.clifft` are refused while the kit's own Clifft result is taken).
`close-campaign` ran from a container of its own (`docker compose run --rm api`). `VERSION.bak-paper9` is `VERSION`
before the line.

**Deployed** 2026-12-17 06:25 UTC, `qccd-official:2e22655`, on the maintainer's word (2026-12-16: "Please enforce
new noise model in goal3! (joint contribution)", after merging Yuewen Hou's PR #54): the Goal 3 boards are releases
6 (BB72: 7) under `qccd-noise@8`, which is `qccd-noise@7` with its leakage sampled by Clifft 0.14.0 rather than folded
into depolarization. The service takes a shard of a leaking case (one whose gate set names a `clifft_sha256`) only
from Clifft, of that case's `circuit.clifft`, and a case is a circuit by both files, so a Stim-sampled shard never
pools into it. Derived from `qccd-official:7409da7` on the droplet, COPY only: the 87 files under `qccd/` that
`2e226552` adds or changes since `7409da70` (each the commit's blob, LF; the files it deletes, the Shor code, stay in
the image, unused) and clifft 0.14.0 unpacked into site-packages (PyPI's cp312-abi3 manylinux_2_28 wheel: `clifft/`,
`clifft.libs/`, its dist-info; Python 3.14 loads it, and its one requirement, numpy, is there); image
`sha256:b0ffae1b7c45`, 41 layers. The studio template changed with PR #54 (`evaluate.js`, `noise.js`); the 93 stored
submissions keep their pages as drawn (none is under a model that leaks), not redrawn. Rehearsal in
`/root/qccd-2e22655` on a copy of the database, old image against new: the 16,100 cases of the 13 campaigns keep
their status and every count, the 65 leaderboards their rows; the new image adds the eight boards, empty, and names
`qccd-noise@8` as Goal 3's model. In a container held to one CPU, as the grader is, clifft imports, `cores()` is 1 (the
cgroup quota, not the droplet's two), and one surface-3 kit's `circuit.clifft` drawn by the kit's `run.py` and by
`qccd.qec.leakage` with one seed gives the same 2,000 shots, identical to the operator's on Windows (about 200 us a
shot on one core). Live: the four containers on `2e22655`; health and 73 leaderboards 200; a kit downloads; an
unsigned claim answers 401; every campaign's counts as before. Rollback: `*.bak-7409da7`.

**Site** 2026-12-16 05:18 UTC, with the campaign below: `board/goal3/index.html` and the 231 point pages of
`goal3-paper@9`'s cases, from `7409da70` and the commit that carries this record. The study page names
`qccd-physics@7` as the graded table, its cost table reads "readout 120 µs" and "preparation, reset 10 µs", its
codes are releases 5 (BB72: 6), and the note above the noise runs says which table each side is on (the noise
campaign `qccd-physics@6`, a readout 150 µs and a reset 20 µs). Each point page is `goals/goal3/pages.py` on the
campaign's own program and re-priced machine: its machine listing reads `measure ... us 120` and `reset ... us 10`,
and its lede gives the shorter round. Built with the live page's search index against the live page as it was (39
differences, all of them the table's id, the two durations, the release ids and the new note; md5 checked on the
droplet before the install); the Tasks page and the noise campaign's files came out byte-identical to the live
ones and were not sent. Installed `qccd:qccd 644`; the visitor still gets 401. The three Helios pages that no
campaign case names (color5, color7, surface5) are as they were. Backup
`/root/qccd-site-backups/before-physics7-20261216.tar` (455 MB: the study page, the Tasks page and every point page).

**Campaign `goal3-paper@9`** loaded 2026-12-16 04:58 UTC, on the maintainer's word (2026-12-15: "Full rollout
now", after Ke Sun: a measurement takes 120 us and a reset 10 us, the paper's values), and `goal3-paper@8` closed.
The same 231 cases and compiled programs as `goal3-paper@8`, in both gate sets, under releases 5 (BB72: 6):
`goals/goal3/campaign.py renoise` reads each of `@8`'s kits, first writes its circuit again from the kit's own
machine and requires the kit's bytes (462 of 462), then prices the machine by `qccd-physics@7`, times the program
and judges it by its rules again (462 pass) and writes the circuit; `build` at `7409da70` made the 462 kits (seed
base 20261217; a target of 400 logical errors a case; shards sized by each case's pooled rate in `goal3-paper@7`).
Every round is shorter, by 0.01% to 0.84%. Nothing was compiled again and nothing was sampled. Kits in
`/opt/qccd-official/kits/goal3-paper@9/` (423 MB, every SHA-256 checked after the upload), hard-linked into the
site's `board/goal3/kits/` in place of `@8`'s links (the same paths); `@8`'s kits stay. At the close
`goal3-paper@8` stood at 231 unfinished, 60 of them with shots from 60 claims, none without a result; its results
and rates stay readable. Rehearsal and the database before: `/root/qccd-paper9` (the live image `7409da7` on a
database copy, 44 checks: as for `@8`, and each case's round shorter than in `@8` by under 2%, the releases at
120 us and 10 us where `@8`'s carried 150 us and 20 us, every kit's machine at the two durations and passed by
the grader's physics test under its release). The first `close-campaign`, run inside the api container as before,
was killed with the container (exit 137: the api's 256 MB limit, of which the service held 226 MB since the list
of campaigns keeps every case's status); the container restarted by itself in a second, and the close was run
again from a container of its own (`docker compose run --rm api ... close-campaign`), which is the way to run it
from now on. `VERSION.bak-paper8` is `VERSION` before the line.

**Deployed** 2026-12-16 00:33 UTC, `qccd-official:7409da7`, on the same word: the Goal 3 boards are releases 5
(BB72: 6) on `qccd-physics@7`, the paper's table with a measurement of 120 us and a reset of 10 us
(`qccd-physics@6` had 150 us and 20 us). Derived from `qccd-official:e02c3f8` on the droplet, COPY of 34 files:
`qccd/workspace/physics/qccd-physics@7.json`, the eight release folders and `qccd/arch/paper.py` as `7409da70` has
them (LF, each the commit's blob); image `sha256:436dae0e595c`. Rehearsal in `/root/qccd-7409da7` on a copy of
the database, old image against new: the 15,869 cases of the twelve campaigns keep their status and every count;
the tasks go from 57 to 65, the eight added being the new releases with empty boards; no leaderboard changes.
On 84 of `goal3-paper@8`'s kits the image prices each machine as the operator did (the grader's physics test
passes the re-priced machine under releases 5 and refuses the old one) and writes its circuit: 82 are the
operator's byte for byte, and 2 (surface d=5) differ in one idle probability at the fourteenth significant digit
(Linux against Windows arithmetic, as before). Live: the four containers on `7409da7`; health and 65 leaderboards
200; a kit downloads; an unsigned claim answers 401; every campaign's counts as before. Rollback: `*.bak-e02c3f8`.

**Deployed** 2026-12-15 05:03 UTC, `qccd-official:e02c3f8`, on the maintainer's report ("Why progress bar
disappear?"): the list of campaigns answers in about a second. The study's progress bar is drawn from
`GET /v1/campaigns?kind=all`, and the list computed every case of every campaign from every accepted result on
each request: 19 s on production (240,000 results, the api container's half CPU), longer while results were being
submitted, and the bar stays hidden until the answer comes. It was not the new campaign: `goal3-paper@8` added 231
cases without a result to 15,638. The list now keeps each case's status with the number and the newest time of its
case id's accepted results and computes a case again only when they changed (`e02c3f8d`; an index
`task_results_pooled` on `(case_id, status, created_at)` serves the count, made on start and harmless to an older
image). Derived from `qccd-official:40844f8` on the droplet, COPY of `qccd/official/campaigns.py` and
`qccd/official/db.py` only (LF, each the commit's blob; every file of `/opt/qccd` hashed in both images: those two
differ); image `sha256:139e63eebebf`. Rehearsal in `/root/qccd-e02c3f8`, the live and the new image each on its own
copy of the database under the api container's limits (256 MB, half a CPU): the list of the 12 campaigns and 15,869
cases is the live image's word for word, 20 s the first time after a start and 0.4 s after; with 1, 30 and 300
accepted results arriving on `goal3-ladder@4` it says what a computation from nothing says (0.5 s for the first
two; 300 at once take the one pass over the campaign, 16 s). More memory does not help the live image (768 MB:
19 s), so the limits stay. Live: the list took 19.1 s before the switch and 18.7 s, 1.2 s and 0.9 s after; every
campaign's counts as before; the four containers on `e02c3f8`; health and 57 leaderboards 200; a kit downloads;
an unsigned claim answers 401; no error in the api log. The bar draws on the study page and on the Tasks page
(Chrome against the live server). After a restart the first reading of the list is the slow one. Other answers
are computed as before: one campaign with its cases (`GET /v1/campaigns/<id>`) and a claim still read every
accepted result of the campaign. Rollback: `*.bak-40844f8`.

**Site** 2026-12-15 02:57 UTC, with the campaign below: `board/goal3/index.html` and the 231 point pages of
`goal3-paper@8`'s cases (`board/goal3/p/<code>/<point>.html.gz`), from `edddf3ab` and the commit that carries this
record. The point pages are `goals/goal3/pages.py` on the campaign's own programs with `qccd-noise@7`, so a
page's Noise mode books `crosstalk_near` (3.15e-4) and `crosstalk_far` (6.45e-5) at each measurement step; the
study page names `qccd-noise@7` as the graded model and its crosstalk row is the new rule. The noise campaign
`goal3-ladder@4` stays on `qccd-noise@6`, of `goal3-paper@7`: the page draws the noise runs and the speed runs
beside `goal3-paper@7`'s cases (read from the server, closed campaigns answer) and says so above them. The archive
toggle names its own model (`qccd-noise@3`). Built with the live page's search index, against the live page as it
was (md5 checked on the droplet before the install); the Tasks page and the noise campaign's index came out
byte-identical to the live ones and were not sent. Checked before the install, in Chrome against the live server:
the study page (surface d=3 and BB72: every case of `goal3-paper@8` unfinished with no shots, the noise run
"without crosstalk" with `goal3-ladder@4`'s rates and the note) and two point pages' Noise mode. Installed
`qccd:qccd 644`; the visitor still gets 401. The site holds 168 older point pages that no campaign case names
(earlier sweeps' sizes, three Helios points): they are as they were. Backup
`/root/qccd-site-backups/before-noise7-20261215.tar` (the study page, the Tasks page and every point page).

**Campaign `goal3-paper@8`** loaded 2026-12-15 02:50 UTC, on the maintainer's word (2026-12-14, on releases 4:
"Push + grader + campaign"), and `goal3-paper@7` closed. The same 231 cases and compiled programs as
`goal3-paper@7`, in both gate sets, every circuit written again under releases 4 (BB72: 5) and `qccd-noise@7`:
`goals/goal3/campaign.py renoise` reads each of `@7`'s kits, first writes its `qccd-noise@6` circuit again and
requires the kit's own bytes (462 of 462), then writes the `qccd-noise@7` one; `build` at `edddf3ab` made the 462
kits (seed base 20261216; a target of 400 logical errors a case; a shard sized by the case's pooled rate in
`goal3-paper@7`, which the new model moves a little, so the estimate is only that). Nothing was compiled again and
nothing was sampled: every circuit is new to the server, so every case starts with no shots, and sampling them
is the contributors' work. Kits in `/opt/qccd-official/kits/goal3-paper@8/` (423 MB, every SHA-256 checked after
the upload), hard-linked into the site's `board/goal3/kits/` in place of `@7`'s links (the same paths); `@7`'s
kits stay, because its accepted results were sampled from them. At the close `goal3-paper@7` stood at 224
finished and 7 disputed, with 13 claims without a result, all expired more than twelve hours before; its results,
rates and kits stay readable, and the 7 disputes stay as they are. Rehearsal and the database before:
`/root/qccd-paper8` (the live image `40844f8` on a database copy, 42 checks: the model, the same cases with the
same gate sets, ions, times, rounds, decoders and rule sets as `@7`, releases that pin `qccd-noise@7`, the seed
base unused, no circuit shared with a loaded campaign, every kit's hash, circuit and model, the add idempotent,
`@7`'s and `goal3-ladder@4`'s statuses unchanged by the add and by the close, a claim on closed `@7` refused,
`goal3-ladder@4` still takes a claim and a result, a claim and an accepted result for a case of each code in both
gate sets, a claim of every case, every leaderboard answers). `VERSION.bak-paper7` is `VERSION` before the line.

**Deployed** 2026-12-15 00:33 UTC, `qccd-official:40844f8`, on the same word: the Goal 3 boards are releases 4
(BB72: 5) under `qccd-noise@7`, measurement crosstalk by distance (Ke Sun, 2026-12-14: after a measurement step an
unmeasured ion in a measured ion's trapping site takes 2.1e-4, any other 4.3e-5, once per step; as DEPOLARIZE1
3.15e-4 and 6.45e-5). Derived from `qccd-official:eb49d87` on the droplet, COPY of 36 files: the model's text
`qccd/evalset/library/qccd-noise@7.eval`, the eight release folders, `qccd/qec/extract.py` and
`qccd/official/service.py` as `40844f81` has them (LF, each the commit's blob), and `qccd/qec/noise.py` as the
live image had it with the six lines that register the model; image `sha256:e3e29593116d`. Rehearsal in
`/root/qccd-40844f8` on a copy of the database, old image against new: the 15,638 cases of the eleven campaigns
keep their status and every count; the tasks go from 49 to 57, the eight added being the new releases with empty
boards; no leaderboard changes. The image writes the `qccd-noise@7` circuit of 104 kits: 96 are the operator's
byte for byte, and 8 (all surface d=7) differ in one to seven idle probabilities at the fourteenth significant
digit (Linux against Windows arithmetic; the live image differed in the same way under `qccd-noise@6`). So a kit's
`regenerate.py` may stop at that digit on another platform, while `run.py` samples the kit's own circuit, whose
SHA-256 is what the server pools by. Live: the four containers on `40844f8`; health and 57 leaderboards 200; a
kit downloads; an unsigned claim answers 401; every campaign's counts as before. Rollback: `*.bak-eb49d87`.

**Campaign `goal3-ladder@4`** loaded 2026-12-13 22:43 UTC, on the maintainer's word ("This should also be part of
joint contribution and progress bar"), and `goal3-ladder@3` closed. Built by `ladder_campaign.py build` at
`7aa8c213` (seed base 20261215, `--of-rates` from `goal3-paper@7`'s pooled rates): 3,508 cases, which are `@3`'s
2,584 with the same circuits, targets and steps (so every accepted result of `@3` counts here) and 924
shuttling-speed cases, each of `goal3-paper@7`'s 231 machines compiled again with its rails at 1, 2, 8 and 16 m/s
(MS only, RZZ refused; a shard is sized by its base case's pooled rate to about 200 logical errors). 6,006 kits in
`/opt/qccd-official/kits/goal3-ladder@4/` (863 MB), hard-linked into the site's `board/goal3/kits/ladder/` in place
of `@3`'s links; `@3`'s kits stay, because its accepted results were sampled from them. Site, same minute:
`board/goal3/index.html` (it names `goal3-ladder@4`, and the speed section counts its speed cases) and
`board/goal3/ladder/campaign.json`; the Tasks page and the case files were already the built ones. At the close
`@3` had open claims: 16 of the operator's, stale, and 17 of another contributor's, in flight. A close stops new
claims only, and a result for a seed already claimed is still taken. Backup
`/root/qccd-site-backups/before-ladder4-20261213.tgz`. Rehearsal and the database before: `/root/qccd-ladder4`
(the live image `eb49d87` on a database copy: the seed base unused, every `@3` case in `@4` with the same circuits,
targets and steps, 924 speed cases, MS only, every kit's SHA-256 checked, the add idempotent, the default listing
and `goal3-paper@7` unchanged, `@3`'s statuses the same in `@4` before and after `@3` closes, a claim on closed `@3`
refused, a claim and an accepted result at the sized shard for a speed case of each code, every leaderboard
answers). The bar went from 35.3% (993 of 2,815 cases finished) to 26.6% (996 of 3,739): the 924 new cases are
not sampled yet.

**Site** 2026-12-13 14:55 UTC: the study's section on the shuttling speed, on the maintainer's word ("This should
also be part of joint contribution and progress bar. You should also clearly show the Plot of the sweep!!!"):
`board/goal3/index.html` (section 3, "The shuttling speed": every code's rate or time per round against the speed,
each case compiled again at 1, 2, 8 and 16 m/s; the noise panel's speed choices), `board/goal3/tasks/index.html`
(level 4, not offered while the noise campaign has no speed case) and the surface codes' case files (their old
speed part dropped: the speed is in the page), from `37e85f13` (branch `speed-sweep-campaign`) with the speed
compiles made so far (surface d=3 and d=5, colour d=3 and d=5 whole, surface d=7 in part), read from a snapshot
cut at whole lines. Built with the live pages' search index: the noise campaign's index and the colour codes' case
files came out byte-identical to the live ones. The noise campaign that samples the speed cases comes next.
Installed `qccd:qccd 644`; the visitor still gets 401. Backup `/root/qccd-site-backups/before-speed-page-20261213.tgz`
(the six older backups of these pages deleted); upload in `/root/qccd-speed-page`.

**Deployed** 2026-12-13 07:42 UTC, `qccd-official:eb49d87`, and **Site** the same minute, on the maintainer's word
("But you should also show the progress change if only one person make submission!"): `GET /v1/campaigns` gives
each campaign `reached`, its unfinished cases whose results reached the target, and the study's bar draws them
lighter after the finished cases, with their own count (`eb49d87b`, branch `study-bar-one-person`). Derived from
`qccd-official:6f373b2` on the droplet, COPY of `qccd/official/campaigns.py` from `eb49d87b` only (LF, its git hash
the commit's blob; the live image's file was `6f373b2f`'s); image `sha256:7dc588409270`; no page the service draws
changed (no redraw). Rehearsal in `/root/qccd-eb49d87` on a copy of the database, every campaign (`kind=all`): the
12,130 cases of the ten campaigns keep their status and every count is the same; the old image gives no `reached`,
the new one gives each campaign its unfinished cases whose target is reached (`goal3-ladder@3` 1,428, `goal3-paper@7`
0). Live: the queue was empty; the four containers on `eb49d87`; health and 49 leaderboards 200; a kit downloads; an
unsigned claim answers 401; the open campaigns' counts as before, with `reached`. Rollback: `*.bak-6f373b2`.
Site: `board/goal3/index.html` and `board/goal3/tasks/index.html` from `eb49d87b`, built with the live pages' own
search index (the same build from `321f97d7` gave both live pages byte for byte); installed `qccd:qccd 644`; the
visitor still gets 401. Backup `/root/qccd-site-backups/before-bar-one-person-20261213.tgz`.

**Deployed** 2026-12-13 04:33 UTC, `qccd-official:6f373b2`, on the maintainer's word ("There shouldn't be such a
limit"; "Yes"): no daily limit on Goal 3 task claims or results (`6f373b2f`, PR #51). A contributor sampling one
shard after another had been refused the 1,001st claim in 24 hours; the 500 open claims a person may hold stay.
Derived from `qccd-official:938be89` on the droplet, COPY of `qccd/official/campaigns.py` from `6f373b2f` only (LF,
its git hash the commit's blob; the live image's file was `938be896`'s, so nothing else changed); image
`sha256:1a58e4647b75`; no page the service draws changed (no redraw). Rehearsal in `/root/qccd-6f373b2` on a copy of
the database: old and new images give the 1,552 cases of the seven board campaigns the same status; the account at
1,000 claims in 24 hours is refused a claim by `938be89` (`rate_limited`) and granted one by `6f373b2`. Live: the
queue was empty; the four containers on `6f373b2`; health and 49 leaderboards 200; both open campaigns' counts as
before; a kit downloads; an unsigned claim answers 401; that account's next claim was granted. Database before:
`/root/qccd-6f373b2/official-before-6f373b2.db`. Rollback: `*.bak-938be89`.

**Deployed** 2026-12-12 21:29 UTC, `qccd-official:938be89`, on the maintainer's word: a reproduction zip built
from a kit whose `run.py` samples with sinter by default (the kits of `goal3-paper@7` and `goal3-ladder@2`) names
`--serial` in each seed's command, so the command draws that seed's own shots as the earlier `run.py` did; a
result that says sinter sampled it is marked `(sinter)` and its command draws a fresh sample. Derived from
`qccd-official:f8a87f0` on the droplet, COPY of `qccd/official/campaigns.py` from `938be896` only; no page the
service draws changed (no redraw). Rehearsal in `/root/qccd-938be89`: old and new images on a copy of the
database give every case the same status; 203 reproduction zips built again, each command naming `--serial`
exactly when its kit takes it; every leaderboard answers. The three cached zips `f8a87f0` had built from the new
kits were removed (`stalezips.py`). Rollback: `*.bak-f8a87f0`.

**Legacy files deleted** 2026-12-12, on the maintainer's word ("you must delete all Legacy files"): every kit
of a closed campaign that no accepted result needs (`/root/qccd-prune`: `plan.py`, `rehearse.sh`, `prune.py`;
`goal3-paper@6`, `@5` and `goal3-ladder@1` keep only their manifest, since `goal3-paper@7` holds a kit of each of
their circuits and `_kit_of_circuit` then builds a result's zip from it; `goal3-paper@3` keeps 23 kits and
`goal3-6ms@1` one), the 53 images older than `fef2a8c` and the Docker build cache, and the old copies of site
pages in `/root` and `/root/qccd-site-backups` (`legacy.sh`, `legacy.list`). **Only `f8a87f0` and `fef2a8c` remain
to roll back to**: the `*.bak-<tag>` files of older images name images that are gone. Disk 99% to 61%.

**Site** 2026-12-13 02:27 UTC: `board/goal3/index.html` and `board/goal3/tasks/index.html` from `bd1a03c7`, for the
maintainer's request ("Please also add 1. Uniform noise 2. A main progress bar at top: How many percentage data
points have been completed"). The noise panel is one list with Uniform noise beside the full model; both pages
open with the main progress bar, read from `GET /v1/campaigns?kind=all`. Built with the live pages' own search
index: the home page, the Co-Design Research index and every noise file came out byte-identical to the live
ones, so the upload is these two pages. Installed `qccd:qccd 644`; the visitor still gets 401. Backup
`/root/qccd-site-backups/before-uniform-bar-20261213.tgz`; upload in `/root/qccd-uniform-bar`.

**Campaign `goal3-ladder@3`** loaded 2026-12-13 02:09 UTC, on the maintainer's word (the noise experiment is
"only ... one feature at a time, instead of accumulating features"; the full model with one factor off: "Yes!!!";
the campaign rebuilt without the step-by-step cases: "Yes"), and `goal3-ladder@2` closed. Built by
`ladder_campaign.py build` at `f7e7d7b2` (seed base 20261214): 2,584 cases, which are `@2`'s 3,997 less the 1,413
that only switched the factors on in a fixed order; every case is a circuit `@2` had, with the same target (2,122
under the same id, the rest named by a step that is still run). 5,082 kits, hard-linked into the site's
`board/goal3/kits/ladder/` in place of `@2`'s; `@2` never had a claim or a result, so its 7,908 kits were deleted
(990 MB; its `manifest.json` stays). Site, same minute: the study page (it names `goal3-ladder@3`), the Tasks
page (three levels), the six sampled codes' case files (the run of every factor is `full`) and
`board/goal3/ladder/campaign.json`; the panel's own pages (Full model, or the full model with one factor off) went
in at 01:31 UTC. Backup `/root/qccd-site-backups/before-ladder3-20261213.tgz`. Rehearsal and the database before:
`/root/qccd-ladder3` (the live image on a database copy: every kit present, the default listing and
`goal3-paper@7`'s statuses unchanged, a claim and an accepted result in MS and RZZ for a case of each of the eight
codes, a claim on closed `@2` refused, every leaderboard answers).

**Campaigns `goal3-paper@7` and `goal3-ladder@2`** loaded 2026-12-12 20:39 and 21:07 UTC, on the maintainer's
word ("we should set ±10% as the goal"), and `goal3-paper@6` and `goal3-ladder@1` closed. `@7` is `@6` made again
by `goals/goal3/campaign.py retarget` (the same 231 circuits, so every accepted result pools; target 400 logical
errors a case, shards sized by each case's pooled rate; seed base 20261212): 62 cases stay finished, 72 are
unfinished again (203 to 384 errors), 2 disputed as before. `goal3-ladder@2` is the ladder of `@7` built by
`ladder_campaign.py build` at `f298c132` (the 3,997 cases and circuits of `goal3-ladder@1`, which never had a
claim; target 400, 2,254 cases sized by the rate the ladder measured; seed base 20261213). A site kit under
`board/goal3/kits/` is a hard link to the open campaign's kit in `/opt/qccd-official/kits/<id>/`. Rehearsals on
database copies and the databases before each change: `/root/qccd-paper7`, `/root/qccd-ladder2`.

**Campaign loaded** 2026-12-01 12:05 UTC: `goal3-6ms@1` (manifest SHA-256 `003ccb06fc3ac7a0`), 218 cases
(surface3 21, color3 21, surface5 28, color5 31, surface7 30, color7 29, hgp58 30, bb72 28), each in ms and
rzz: 436 kits, compiled at `6069f761` (6 m/s, `qccd-physics@4`, `qccd-noise@5`), every case's rules hold.
Not cases: surface7 helios98 (97 qubits, 82 ring sites) and bb72's four Grid sizes (unroutable, as in the
archive). Kits under `/opt/qccd-official/kits/goal3-6ms@1/` and the site's `board/goal3/kits/`;
`kits_missing` empty; all 436 hashes checked against the manifest. Checked before loading: a surface3 ms
kit and a bb72 rzz kit from a fresh venv (run.py, bposd, regenerate.py: REPRODUCED), and claim, kit
download, run, submit, pooling of two people, an rzz variant, a forged result rejected and kept, and a
variant zip, on a throwaway container of the same image (removed).

**Site** 2026-12-05 04:46 UTC: `board/goal3/index.html` and `board/goal3/tasks/index.html` from `fef2a8c6`, for the
maintainer's request ("their are 231 cases for each gatesets. would be easier to provide a way to submit all result at
once"; "Yuewen is using RZZ gate set with Leakage error, please use different color to show his results"). The Tasks
page gets Claim every case, a batch box with its claims file and `run_all.py`, and Submit results for many files; both
pages draw Yuewen's results in orange (`PEOPLE` in `qccd/site/goal3_tasks.py`). Built as `put()` writes them with the
live pages' own search index; from `405358a8` that build was byte-identical to both live pages, so the upload differs
by this change alone. Installed `qccd:qccd 644`; the visitor still gets 401. Backup
`/root/qccd-site-backups/site-before-g3batch-20261205.tgz`.

**Deployed** 2026-12-05 04:38 UTC, `qccd-official:fef2a8c`, for the same request: **Goal 3 many at once**
(`fef2a8c6`). `POST /v1/campaigns/<cid>/claims` claims one shard of every case in a gate set, `POST
/v1/campaigns/<cid>/results/batch` takes up to 500 results, each item `claim_task`'s or `submit_result`'s own; the
per-person limits rise to 500 open claims and 1,000 claims and 1,000 results a day. Derived from `f455573` with
`qccd/official/campaigns.py` and `service.py` from `fef2a8c6` and nothing else (COPY on the droplet, LF files whose git
hashes are the commit's blobs; `service.py` differs from the image's by the two routes alone, the image's older files
being CRLF); image `sha256:cafb49b99e42`. No page the service draws changed (no redraw). Rehearsed in throwaway
containers of both images on a copy of the production database (removed after): every case of every campaign
identical; a batch claims all 231 cases of `@6` in ms and in rzz, none on a seed another campaign issued, and a second
batch passes over the held ones; a batch of three is checked one by one (accepted, rejected for another circuit, an
error for a non-object); a surface3/grid4x4 result sent in a batch pools with Jack's `@5` result exactly as one sent
alone does; 49 leaderboards answer. Live: the queue was empty; the four containers on `fef2a8c`; health and 49
leaderboards 200; unsigned `claim`, `claims` and `results/batch` answer 401; a kit downloads without signing in (what
`run_all.py` needs). Scripts and logs in `/root/qccd-fef2a8c`. Rollback: `*.bak-f455573`.

**Site** 2026-12-05 04:05 UTC, on the maintainer's word ("yes push"): the landing page `index.html` alone, its footer
naming Apache-2.0 instead of MIT (`b9aa82af`); the one line that changed. Backup
`/root/qccd-site-backups/site-before-apache-landing-20261205.tgz`.

**Site** 2026-12-05 03:52 UTC, on the maintainer's word: `board/goal3/index.html` from `9c66e808`, whose board reads the
campaign again every minute while it is in view (and at once when it comes back into view), drawing again only when a
number changed and not while a reader holds a point. Built as the site build's `put()` writes it, with the live page's
own search index: from `da79d5c1` (before the change) that build was byte-identical to the live page, so the upload
differs from it by the refresh alone. Installed `qccd:qccd 644`; the visitor still gets 401. Backup
`/root/qccd-site-backups/site-before-goal3-refresh-20261205.tgz`.

**Deployed** 2026-12-05 03:37 UTC, `qccd-official:f455573`, on the maintainer's word ("make sure all users can see the
updated LER leaderboard as soon as a user submits"): **a Goal 3 result belongs to its circuit** (`f4555730`). Jack's 21
accepted surface3 results were on `goal3-paper@5` and vanished from the board when `@6` replaced it, although `@6`
compiled every surface3 case to the same circuit. A case's status in a campaign now pools every campaign whose same
case has the same `stim_sha256` in the result's gate set, each result naming its campaign (the case's `campaigns`);
a claim skips seeds another campaign issued on the same circuit (`@4`, `@5` and `@6` share seed base 20261204, so the
first `@6` claim on a surface3 case would have issued Jack's seed again), and a result repeating an accepted draw of
its circuit is refused. **Give every new campaign a seed base of its own.** Derived from `705cdf9` with
`qccd/official/campaigns.py` from `f4555730` and nothing else (COPY on the droplet; the file with LF endings, its git
hash the commit's blob); image `sha256:113b418667e9`. No page changed (stamp `8f4c49a3aa50b4a7`, no redraw). Rehearsed
in throwaway containers of both images on a copy of the production database (removed after): only cases with results
of the same circuit in another campaign change -- on `@6` the 21 surface3 cases (Jack, from `@5`) and four bb72 cases
(Ke Sun, from `@3`, whose circuits `@4` to `@6` kept); every other case of every campaign is identical; no draw pooled
twice; fresh claims on `@6` skip the taken seeds; a variant zip builds; 49 leaderboards answer; `/v1/campaigns` takes
0.37 s (was 0.27 s). Live: the queue was empty; the four containers on `f455573`; health and 49 leaderboards 200; `@6`
open with 21 of its 22 surface3 cases showing Jack's results from `@5`; an unsigned claim answers 401. Scripts and logs
in `/root/qccd-f455573` (`rehearse.sh`, `compare.log`, `newchecks.log`, `live.sh`, `live.log`). Rollback: `*.bak-705cdf9`.

**Campaign `goal3-paper@6`** loaded 2026-12-04 18:50 UTC, on the maintainer's word, and `goal3-paper@5` closed
(no container restarted): 218 of `@5`'s 221 cases and the 13 Cyclone rings that `a3b9de9f` sweeps (every even
ring from a trap an ancilla up to a trap a data qubit, not only those whose traps divide the ancillas): surface3
`cyclone10_n2`, surface5 `cyclone26_n2`, surface7 `cyclone50_n2`, color7 `cyclone20/24/28/32_n3` and
`cyclone38_n2`, hgp58 `cyclone44/48/50/54_n3` and `cyclone58_n2`. 231 cases, each in ms and rzz: 462 kits
(438 MB), built from `a3b9de9f`, manifest file SHA-256 `1c69b249be2659ad` (the service records
`89de68173b944ae7`). **Not in `@6`: Helios on color5, color7 and surface5.** Their rows are prepared, but their
kits were not built: the build machine's memory was held by other long jobs (a color7 Helios kit takes ~38 min,
and its page draw took 16.5 GB), and the maintainer chose to open `@6` without them; `@5` closed with that
reason. Adding them back is a new campaign id. The image stays `705cdf9`. Checked before loading: all 462 kit
hashes against the manifest, and every kit names `goal3-paper@6`; a color7/cyclone38_n2 rzz kit from a fresh venv
with QCCD from GitHub at `a3b9de9f` (run.py with bposd, regenerate.py: REPRODUCED, stim identical, 4,270 `swap`
lines); claim, kit download, run, submit, pooling of two people, an rzz variant, a forged result rejected and
kept, and a variant zip, on a throwaway container (removed), with hgp58/cyclone58_n2. Live: `/v1/campaigns` lists
`@6` open (231) and `@5`, `@4`, `@3`, `@2`, `goal3-6ms@1` closed; the cyclone58_n2 kit downloads; an unsigned
claim answers 401. Site: `board/goal3/kits/` holds `@6`'s 462 zips, the service's own files (`@5`'s moved to
`/root/goal3-paper5-site-kits-20261204`). Scripts and logs in `/root/qccd-705cdf9` (`load6.sh`, `smoke6.log`,
`live6.log`, `kits_nz.log`); `VERSION.bak-paper5` is `VERSION` before this line was added.

**Site** 2026-12-04 18:05 UTC, from `a3b9de9f`: the noise mode of `70984487` (each ion's n̄ on its head at
every zoom, pan and window size; the timeline follows the hottest ion, or the one chosen) on every page the build
draws. 431 changed files at stamp `8cd234497296e57d`: the board entries, the language, rules, machine, physics and
compilation examples, `studio.html`, `micro_grid9x9.html`, the `layers/` copies, `debug/qccd-py.zip` and the
boards' reproduce zips. Also `board/goal3/index.html` with the 13 new Cyclone rings' pages, and 232 of the 234
Goal 3 point pages (`board/goal3/p/`, the 13 new ones included). Not redrawn: color7 and surface5 Helios, which
keep the earlier template. Before uploading: the public Debug catalogue equal to live's (424 rows), no gadgets or
Reproduce subpages, and the unpublished words counted the same as live in each of the 279 public text files and
in `debug/qccd-py.zip`. After: all 663 files byte-identical live, and a public board page in headless Chrome
put every label within 0.3 px of its ion's head at seven views, none overlapping. Backup
`/root/qccd-site-backups/site-before-noise-cyclone-20261204.tgz`.

**Closed campaigns' kits pruned** 2026-12-04, on the maintainer's word (the droplet's disk was 96% full; 88%
after): in `/opt/qccd-official/kits/`, `goal3-paper@2` and `@4` keep only their `manifest.json`, and
`goal3-6ms@1` and `goal3-paper@3` keep their manifest and the 28 kits that accepted results are built from (a
variant's reproduction zip is made from its kit on request, and `kit_path` is read before the cached zip):
Ke Sun's 27 bb72 ms results on `@3` and one surface3 ms result on `goal3-6ms@1`. All 28 still download (200);
a pruned kit answers 404 `no_kit`. Script `/root/qccd-705cdf9/kitprune.sh` (`kits_keep.txt`). Also removed:
the closed campaigns' site kit copies (`/root/goal3-paper*-site-kits-*`), the upload tarballs
`/root/goal3-paper2.tar` and `goal3-paper3.tar`, and the November site uploads `/root/site-up-11*`.

**Site** 2026-12-04 12:02 UTC, from `36d6d27c`: the public Debug page (`debug/index.html`, `config.json`,
`inpage.js`, `qccd-py.zip`) names no Goal 3 point and nothing under `layers/` (it listed 217 Goal 3 points
and 18 layered pages); their rows are `board/goal3/debug-programs.json` (members) and
`layers/debug-programs.json` (`layers`), which answer 401 to a visitor. `board/goal3/index.html` without the
27 archive pages `pages.json` dropped (their page files stay on the server, linked from nowhere). Backup
`/root/qccd-site-backups/site-before-debug-guarded-20261204.tgz`.

**Campaign `goal3-paper@5`** loaded 2026-12-04 07:43 UTC, on the maintainer's word, and `goal3-paper@4` closed
(no container restarted): `@4`'s 217 cases and bb72's four Grid points, which compile since qccdc
`a4521c30406d` routes a layer that no single plan carries in pieces (`ce983b65`; the rows are
`goals/goal3/results/final/bb72.jsonl`). 221 cases, each in ms and rzz: 442 kits (517 MB), built from
`ce983b65`, manifest SHA-256 `cf124d16dec5a40f`; every case's rules hold. The image stays `705cdf9`. Checked
before loading: all 442 kit hashes against the manifest; a bb72/grid10x9 ms kit from a fresh venv with QCCD
from GitHub at `ce983b65` (run.py with bposd, regenerate.py: REPRODUCED, grid-deck's 31 rules hold, stim
identical, 9,024 `swap` lines); claim, kit download, run, submit, pooling of two people, an rzz variant, a
forged result rejected and kept, and a variant zip, on a throwaway container (removed). Live: `/v1/campaigns`
lists `@5` open (221) and `@4`, `@3`, `@2`, `goal3-6ms@1` closed; the grid10x9 kit downloads; an unsigned claim
answers 401. Site: `board/goal3/index.html` and the four bb72 Grid point pages from the `ce983b65` build (backup
`/root/qccd-site-backups/site-before-bb72grid-20261204.tgz`), `board/goal3/kits/` holds `@5`'s 442 zips (`@4`'s
moved to `/root/goal3-paper4-site-kits-20261204`). `debug/` was not uploaded: the public Debug page already
lists Goal 3's points, which waits for the maintainer. Scripts and logs in `/root/qccd-705cdf9` (`load5.sh`,
`smoke5.log`, `live5.log`, `site_grid.log`). `VERSION.bak-paper4` is `VERSION` before this line was added. No
command reopens a closed campaign (`add-campaign` of the same manifest changes nothing): going back to `@4`'s
cases would be a new campaign id, from `@4`'s kits, which stay in `/opt/qccd-official/kits/goal3-paper@4/`.

**Regraded** 2026-12-04 03:08-08:26 UTC, on the maintainer's word, right after the switch to `705cdf9`:
`regrade` of every task queued 86 jobs (14 tasks), all succeeded; still 85 ineligible and one eligible (the rzz
rep9 smoke `os_3dc12022c95973c4`), as on 2026-12-03. `worker redraw` 08:26-09:07 UTC: 86 drawn, 0 failed, every
page at stamp `8f4c49a3aa50b4a7`. **The gap of 2026-12-03 is closed**: each page's Rules pane now shows the set
its grade judged (84 `standard`, 2 `two-layer` as declared), and on all 86 the failing rules equal the current
report's rules stage (R34 and R42 on 56, R34 alone on 17, R34 and R7 on 10, R25 and R34 on 2); only the rep9
smoke shows nothing failing. Scripts and logs in `/root/qccd-705cdf9` (`regrade.sh`, `redraw.sh`,
`redraw.log`, `pagecheck2.sh`).

**Deployed** 2026-12-04 03:08 UTC, `qccd-official:705cdf9`, campaign **`goal3-paper@4`** loaded and
`goal3-paper@3` closed: a physical swap is an instruction of its own on WISE and C2LR (WISE: merge half,
`swap at (1,2)`, split half; C2LR: a `swap` only where two crystals trade legs), and no transport carries one
ion past another (R44, judged from the replay); an entry page judges with the rule set its grade judged
(`f987e6ab`, `ruleset=`); the visitor's Leaderboard lists no Goal 3 board (`705cdf94`). Derived from
`0385083`, COPY of `qccd/`, `arch/`, `Compiler/bridge` from git archive `705cdf94` (1247 files checked, 0
differ); image `sha256:06160344668c`. Page stamp `8f4c49a3aa50b4a7`. Census in `/root/qccd-705cdf9`: a fresh
GHZ entry from the new toolchain is eligible; three stored entries graded again keep their stored verdicts; the
rules stage over the 86 stored submissions fails 85 (R34 all 85, R42 56, R7 10, R25 2, and R20/R21 on the two
two-layer entries by the board's set, which their declared set drops), none trips R44, the rep9 smoke alone
passes. `goal3-paper@4`: the final run compiled again with the swaps, 217 cases (the same as `@3`), each in ms
and rzz (434 kits, 494 MB), built from `705cdf94`, manifest SHA-256 `ca4bad0af4ba66b5`, seed base 20261204;
every case's rules hold. Checked before loading: all 434 kit hashes; a color3 C2LR rzz kit from a fresh venv
with QCCD from GitHub at `705cdf94` (run.py with bposd, regenerate.py: REPRODUCED, c2lr-deck's 41 rules hold);
claim, kit download, run, submit, pooling of two people, an rzz variant, a forged result rejected and kept, and
a variant zip, on a throwaway container (removed). Live: `@4` open, `@3` closed with its reason, a kit
downloads, an unsigned claim answers 401, the leaderboards of ghz4, rep9, suite and goal3_surface3_mem answer
200. Static site from `705cdf94` the same hour: 724 files (every board page at the new stamp, the Goal 3 pages,
the Leaderboard, the Reproduce document pages; backup `/root/qccd-site-backups/site-before-r44-20261204.tgz`),
site kits `@4`'s 434 zips (`@3`'s moved to `/root/goal3-paper3-site-kits-20261204`). Rollback:
`*.bak-0385083`.

**Regraded** 2026-12-03 18:32-23:25 UTC, on the maintainer's word: `regrade` of every task queued 86 jobs, all
succeeded; 85 submissions are now ineligible (the rules stage fails R34, as the `fa0f02f` census found) and one
stays eligible (the rzz rep9 smoke `os_3dc12022c95973c4`). The ten Goal 1 boards went from 51 public rows to 0.
`worker redraw` 23:25-23:44 UTC: 86 drawn, 0 failed, at page stamp `a747ccd81e76da05`. Scripts and logs in
`/root/qccd-0385083` (`regrade.sh`, `redraw.sh`). **Gap found after the redraw** (qccd-de): an entry page judges its
programme with `verify` alone (`qccd/official/pages.py` `render_entry_page` passes no rule set), so a redrawn page
shows R34/R42 holding while its entry's report fails them; the fix is to pass the declared set as `ruleset=`, then
rebuild the image and redraw again.

**Site** 2026-12-03, after the hotfix: the 11 Reproduce document pages (`/reproduce/method/` with its physical-swap
section, and the paper pages) uploaded from the `fa0f02fb` build; backup
`/root/qccd-site-backups/site-before-chain-order-repro-docs-20261203.tgz`.

**Hotfix** 2026-12-03 18:19 UTC, `qccd-official:0385083`: `/v1/leaderboard/suite@1` answered 500 since `5cb88a61`
(a compiler suite's release has no gate sets); a compiler board's leaderboard now answers `gate_sets: []`. Derived
from `fa0f02f` with `qccd/official/service.py` from `0385083d` and nothing else (COPY on the droplet,
`/root/qccd-0385083/hotfix.sh`). Every leaderboard answers 200 after it. Rollback: `*.bak-fa0f02f`.

**Deployed** 2026-12-03 17:54 UTC, `qccd-official:fa0f02f`, campaign **`goal3-paper@3`** loaded and `goal3-paper@2`
closed: chain order is hardware -- parallel lasers hit one chain position in every site (R34), ions leave a chain
from its end (R42), `swap` is an instruction with its positions -- and qccd-de's R43 (a conveyor gate starts in a
full dock). Derived from `4f8ebdc`, COPY of `qccd/`, `arch/`, `Compiler/bridge` from git archive `fa0f02fb`
(1247 files checked in the image, 0 differ). Page stamp `a747ccd81e76da05`. Census in `/root/qccd-fa0f02f`: a
fresh GHZ entry from the new toolchain is eligible; the rules stage over the 86 stored submissions now FAILS 85
(R34 all 85, R42 56 of them; 73 passed under `4f8ebdc`, 12 already failed older rules; none trips R43; the rzz
rep9 smoke `os_3dc12022c95973c4` alone still passes), identical to the trial image `e3835bd`'s census. **The
stored submissions are not regraded and `worker redraw` was not run**: a redrawn entry page judges its programme
by today's rules, so 85 pages would show R34/R42 failing beside an eligible leaderboard row. Both wait for the
maintainer's decision. `goal3-paper@3`: the final run compiled again under these rules, 217 cases (Grid 27, C2LR
59, WISE 84, Cyclone 15, Helios 5, Conveyor 27, the same cases as `@2`), each in ms and rzz (434 kits, 459 MB),
manifest from `fa0f02fb` (SHA-256 `73802d818a9494c8`), seed base 20261203; every case's rules hold; the rows are
`goals/goal3/results/final/`. Checked before loading: all 434 kit hashes against the manifest; a color3 Cyclone
kit from a fresh venv with QCCD from GitHub at `fa0f02fb` (run.py with bposd, and regenerate.py: REPRODUCED, 28
rules, stim identical); claim, kit download, run, submit, pooling of two people, an rzz variant, a forged result
rejected and kept, and a variant zip, on a throwaway container of the image (removed). Live: `/v1/campaigns`
lists `@3` open and `@2` closed with its reason, a kit downloads, an unsigned claim answers 401. Kits at
`/opt/qccd-official/kits/goal3-paper@3/` and on the site at `board/goal3/kits/` (`@2`'s site kits moved to
`/root/goal3-paper2-site-kits-20261203`). The static site was deployed from `fa0f02fb` the same hour (backup
`/root/qccd-site-backups/site-before-chain-order-20261203.tgz`). Rollback: `*.bak-4f8ebdc`.

**Deployed** 2026-12-03 06:18 UTC, `qccd-official:4f8ebdc`, and campaign **`goal3-paper@2`** loaded: Goal 3's
final run on the paper's error model, 217 cases (Grid 27, C2LR 59, WISE 84, Cyclone 15, Helios 5, Conveyor 27),
each in ms and rzz (434 kits, 443 MB), manifest built from `3f50c357` (the commit the kits name), seed base
20261202. The image is `3f50c35` plus `qccd/official/service.py` from `4f8ebdc0` (the goal3 entry names
qccd-noise@6). Kits at `/opt/qccd-official/kits/goal3-paper@2/` and on the site at `board/goal3/kits/` (the
6 m/s kits moved to `/root/goal3-6ms-site-kits-20261202`; the service keeps its copy for the closed campaign).
Checked before loading: every programme judged by its family's set at `3f50c357` (434, no change); all 434 kit
hashes against the manifest; a color3 Cyclone kit from a fresh venv with QCCD from GitHub at `3f50c357`
(run.py, and regenerate.py: REPRODUCED, 28 rules, stim identical); claim, kit download, run, submit, pooling of
two people, an rzz variant, a forged result rejected and kept, and a variant zip, on a throwaway container of
the image (removed). Live: `/v1/campaigns` lists it open, a kit downloads, an unsigned claim answers 401.
Rollback: `*.bak-3f50c35`.

**Deployed** 2026-12-03 04:18 UTC, `qccd-official:3f50c35`: Goal 3 on the paper@2 model -- releases
`goal3_*_mem@3` (bb72 `@4`) on qccd-noise@6 + qccd-physics@6, and Ke's 12-02 rules (gate2 zones, W12 and the WISE
router, R40/R41 Conveyor, Helios to scale with its HS rules, R6 reads gate2), from `3f50c357` (qccd-3e's merge).
Derived from `cbaeb24`, COPY of `qccd/`, `arch/`, `Compiler/bridge`. Census in `/root/qccd-3f50c35`: the rules
stage over every stored submission identical; full grades of a GHZ entry, the rzz rep9 smoke and a Goal 3
surface3 entry identical; the goal3 board picks releases @3 / bb72 @4 on noise@6 (was @2 / @3 on noise@5).
`worker redraw` drew all 86 entry pages (0 failed) at page stamp `59af13a2227ff036`. Rollback: `*.bak-cbaeb24`.

**Deployed** 2026-12-01 23:24 UTC, `qccd-official:cbaeb24`: the Noise mode on every design page, and the
evaluation's run joined to the programme by the instruction itself. `build_run` had keyed the replay's cycles
and heat probe by `instr.id`, and Goal 3's Grid programmes reuse ids 0..41, so a later instruction's time
and heat landed on an earlier step (on the d=3 Grid point the idle dephasing came out 0.0133 instead of
0.0107). Also carries `397f761a` (cyclone-deck with Y7), whose own image `qccd-official:397f761` was censused
but never switched. Derived from `qccd-official:dd1d8c5` on the droplet: COPY of `qccd/`, `arch/` and
`Compiler/bridge` from the git archive of `cbaeb249` (1213 files == image). Census in `/root/qccd-cbaeb24`
(`noise_census.py`: every stored submission's noisy circuit sha256, noise budget and `metrics.eval` values,
under both images): 86 of 86 identical, none with repeated instruction ids, so nothing to regrade; full
grades of the GHZ entry, the rzz rep9 smoke and a Goal 3 surface3 entry equal `397f761`'s. `worker redraw`
drew all 86 entry pages (0 failed, 16 min) at page stamp `a12f192b260d051b`; a public entry page carries the
Noise button. Rollback: `*.bak-dd1d8c5`.

**Deployed** 2026-12-01 19:47 UTC, `qccd-official:dd1d8c5`: one `OfficialError` however the api starts. The
api runs as `python -m qccd.official.service serve`, so its handlers live in `__main__`, and `campaigns.py`'s
`from .service import OfficialError` loaded a second class the handlers did not catch: every refusal from the
campaign code (sign in, closed campaign, unknown case, bad input) had answered a bare 500 since campaigns
shipped. The class now lives in `qccd/official/errors.py`. Derived from `qccd-official:7a8932c`, COPY of the
three files from `dd1d8c50`. Checked live: an unsigned claim answers 401 `unauthorized`, an unknown campaign
404. Rollback: `*.bak-7a8932c`.

**Deployed** 2026-12-01 19:39 UTC, `qccd-official:7a8932c`: Goal 3 on the paper's table. `qccd.arch.paper` and
`qccd-physics@5` (4 m/s on each rail's real length, background heating 29 quanta/s on every ion, junction
1 µs and 4e-3 quanta, split/merge 80 µs and 1 quantum, in-chain swap 200 µs and 2, each family's steps
composed from those rows); Goal 3 releases 2 (bb72: 3) on `qccd-noise@5` and the `helios` table with
`"pricing": "paper"`, so the grader measures a design's geometry and ignores the lengths it declares; the
Goal 3 board picks its releases by goal, not by noise, and ranks by the release's table (`T_helios`); the
`close-campaign` command (campaigns gain `closed_at`, `closed_reason`; a closed campaign refuses claims with
409 `campaign_closed` and keeps its record). Derived from `qccd-official:a1fb32a`, COPY only (`qccd/`, `arch/`,
`Compiler/bridge` from the git archive of `7a8932c1`; 9 layers). Census in `/root/qccd-7a8932c`: the rules
stage over every stored submission identical; full grades of a GHZ entry, the rzz rep9 smoke and a Goal 3
surface3 entry identical but for their seconds; on a copy of the database WITH its WAL (the first copy
without it showed no campaign tables) the two columns are added, every row count kept, closing is idempotent
and a claim then answers 409. After the switch `goal3-6ms@1` was closed with `close-campaign` ("Replaced by
goal3-paper@1 ...") and the nginx stopgap that had refused its claims (in `/etc/nginx/snippets/qccd-official.conf`,
backup `.bak-20261201-stopgap-removed`) was removed. Rollback: `*.bak-a1fb32a`.

**Deployed** 2026-12-01 01:09 UTC, `qccd-official:a1fb32a`: the studio template at page stamp
`b10bbae93fbc0574` (junction electrodes drawn), real element sizes (`qccd.arch.sizes`), and
`qccd-physics@4` + `qccd-noise@5`, the paper's Helios-based table Goal 3's campaign `goal3-6ms@1` compiles
on at 6 m/s. **Flattened**: the chain of images derived FROM one another had reached Docker's layer limit
(`ce643a1` held 123 layers; the build stopped with "max depth exceeded"), so `Dockerfile.derive` copies
`ce643a1`'s whole filesystem into one layer (`FROM scratch`, `COPY --from=prod / /`) and declares its config
again; the image has 5 layers. Checked: the config (user, env, cmd, workdir, entrypoint) equals
`ce643a1`'s, and outside `qccd/`, `arch/` and `Compiler/bridge` all 14,088 entries under /opt /usr /etc
/bin /lib /sbin /var /root /home have the same mode, owner, size and SHA-256 but the per-container
`/etc/hostname` and `/etc/hosts`; `qccd/`, `arch/` and `Compiler/bridge` are the git archive of `a1fb32a6`
(1176 files == image). Census in `/root/qccd-a1fb32a` against `ce643a1`: the rules stage over every stored
submission identical; full grades of a GHZ entry, the rzz rep9 smoke and a Goal 3 surface3 entry identical
but for their seconds. `worker redraw` drew all 86 entry pages (0 failed), every one at the new stamp.
Rollback: `*.bak-ce643a1`. The next derive can go FROM this image again (5 layers).

**Deployed** 2026-11-30 23:42 UTC, `qccd-official:ce643a1`: Goal 3 shared tasks (section "Goal 3 tasks"
below: campaigns, claims, results with a declared gate set and decoder, variants, kits and reproduction
zips), and the Goal 3 compilers' broadcast packing, WISE odd-even reconfiguration and C2LR one-axis gates
with rule C11 in `c2lr-deck`. Derived from `qccd-official:4440ec7` on the droplet, COPY only (`qccd/`,
`arch/`, `Compiler/bridge` from the git archive of `ce643a14`, 1173 files == image); qccdc `9a761f289e00`,
qcheck, runtime and wheels unchanged. The compose file gains the api's kits folder (`QCCD_OFFICIAL_KITS=/kits`,
`./kits:/kits:ro`); the live file was patched in place and now equals this directory's. Census in
`/root/qccd-ce643a1`: the rules stage over every stored submission identical in both images; full grades of
a GHZ entry, the rzz rep9 smoke and a Goal 3 surface3 entry identical but for their seconds; on a copy of the
database the five task tables are created and every existing table is unchanged (schema and row counts).
No regrade, no redraw (no page changed). The site's accounts service gained the grant purpose `tasks` the
same day (`/home/qccd/comments_api.py`, backup `.bak-cfa19d9`). Rollback: `*.bak-4440ec7`.

**Deployed** 2026-11-26 04:33 UTC, `qccd-official:4440ec7`: every design page names its gate set (a
Gate set counter in the head, the set on the Hardware program line), and every leaderboard surface
and reproduce zip names every entry's gate set, MS too. Derived from `qccd-official:9ac563f` on the
droplet, COPY only (`qccd/`, `arch/`, `Compiler/bridge` from the git archive of `4440ec7`, 1169 files
== image); qccdc `9a761f289e00`, qcheck and compose unchanged. Census in `/root/qccd-4440ec7`: the
rules stage over all 86 stored submissions identical in both images; full grades of a GHZ entry, the
rzz smoke `os_3dc12022c95973c4` and a Goal 3 surface3 entry identical. `worker redraw` drew all 86
entry pages (0 failed). Rollback: `*.bak-9ac563f`.

**Deployed** 2026-11-25 05:24 UTC, `qccd-official:9ac563f`: the native gate set is a declared
property of an entry. A bundle names `manifest.gate_set` when its program is in `rzz` (R, VZ and
RZZ, Quantinuum's set; `ms`, the default, by naming none); the grader checks that the program's
pulses, its meta and its certificate agree with the declaration and that the board takes the set
(a release may list `gate_sets`; none listed takes every set); the report, the API's entry rows
and the leaderboards name a non-default set. The image also carries every commit since `d8211aa`
(it was the first deploy since 2026-11-09). Derived from `qccd-official:d8211aav` on the droplet,
COPY only: `qccd/`, `arch/` and `Compiler/bridge` from the git archive of `9ac563f` (1169 files ==
image) and the published Linux qccdc `9a761f289e00` (`--gate-set ms|rzz`); qcheck, runtime and
compose unchanged. Census in `/root/qccd-9ac563f`: the rules stage over all 85 stored submissions
identical in both images; full grades of a GHZ, rep3xz, rep5xz and Goal 3 surface3 entry identical.
Smoke: a ring design on `rep9@1` compiled by that qccdc in `rzz`, uploaded PRIVATE by the operator
uploader `deploy-smoke-9ac563f` (quota 2; key revoked, token deleted) as `os_3dc12022c95973c4`:
eligible, all stages passed, report `gate_set: rzz`, equal to the local grade. Then `worker redraw`
drew all 86 entry pages (0 failed). Rollback: `.env.bak-d8211aav`, `VERSION.bak-d8211aav`,
`docker-compose.prod.yml.bak-d8211aav`.

**Deployed** 2026-11-03 17:47 UTC, `qccd-official:167c1cc`: release `bb144@2`, the BB
[[144,12,12]] board as Bravyi et al.'s syndrome round. The commit, `167c1cc`, is pushed to
`compiler` and `website/invitations`. The user chose the circuit ("Bravyi's circuit as
published") and the scope ("Ship with what compiles"): the compiler keeps gate order, and for the
BB code that order is the paper's.
- `bb144@2` is one round of the depth-8 schedule of Fig. 5 of arXiv:2308.07915: one ancilla per
  check (288 ions), its 864 CNOTs in the schedule's order, with bb144@1's physics, metrics and
  limits. Digest `sha256:281e4384…`. Its starter is ring(146, 2, 144) with junction corners.
- `bb144@1` still loads by id and keeps its (empty) board; `find_board("bb144")` now gives
  `bb144@2`.
- Also in the range, and not read by the grader: Goal 3 rejudged (`9ff9662`, `45f27c4`),
  `qccd/site/goal3.py`.

Built ON THE DROPLET from `qccd-official:7136b0c`, COPY only (`/root/qccd-167c1cc`). `qccd/`,
`arch/` and `Compiler/bridge` are the git archive, and all 784 files equal the image's. Against
7136b0c's image only the release `bb144@2` and `qccd/site/goal3.py` differ. The compose file is
unchanged (grader 2g, 256 MB stack).

Census before the switch (`census_167c1cc.sh`, 7136b0c's kit with the tags moved and the
starter's grade added, about 29 minutes):
- The rules stage over all 85 stored archives was identical in both images.
- The declared-rules census gave 85/85 with the same scored device, rules verdict and metrics.
- The evaluation census gave two lines, both the same archive: `os_5dc1303bbb7eb941` and its
  re-upload `os_d71928ec40b693f0` (7136b0c's smoke), T_quantinuum 114.844 -> 109.072. This is the
  census tool's known difference (above).
- Goal 1, Goal 3 and all 31 boards were identical, and `bb144@2` was added. The C2LR reference
  bundle graded as before.
- The `bb144@2` starter graded eligible in 326.6 s under the grader's 2g and 256 MB stack:
  T_jones 1,000.77 ms, 3,928 instructions, every stage passed.

No production upload: the starter's grade above ran in this image under production's limits, and
the board has no entries yet.

The site got the rebuilt `board/bb144/`: 12 entry pages, the index and the manifest. The 29 old
entry pages were removed, not redirected. Also deployed:
- 17 pages built whole from `167c1cc`: the boards' release lists, the home page's count and Learn.
- The Debug Open list's BB rows, swapped in place.
- The search index embedded in 551 other pages, swapped in place.

`rules/index.html` and `debug/qccd-py.zip` stay as 7136b0c deployed them; the first got the index
swap only. The backup is `/root/qccd-site-backups/bb2-20261103T174801Z/`. Rollback is
`*.bak-7136b0c`.

**Deployed** 2026-11-03 17:13 UTC, `qccd-official:7136b0c`: the rule language no longer counts
transport stamped with a circuit operation as carrying it out. The commit, `7136b0c`, is pushed to
`compiler` and `website/invitations`. The user decided the reading ("Change the rule's reading")
and approved the switch.
- `performers(c)` now reads only the gates, measurements and resets stamped with c, and so do
  `first`, `last` and `performed`.
- Before, R25 and R26 failed on qccdc's race-track pass, which stamps the split after a gate layer
  with every gate of the layer, although no gate moved. An entry declaring the `cyclone` set and
  compiled through the race track would have been refused, though check_cert's order check passes
  it.
- The schedule reading is unchanged: it only ever matches two-qubit gates.
- Also in the range, and not read by the grader: `qccd/site/goal3.py` and `qccd/site/evaluation.py`.

Built ON THE DROPLET from `qccd-official:6c2c076`, COPY only (`/root/qccd-7136b0c`). `qccd/`,
`arch/` and `Compiler/bridge` are the git archive, and all 781 files equal the image's. The image
differs from 6c2c076's in exactly those three files. The compose file is unchanged (grader 2g,
256 MB stack).

Census before the switch (`census_7136b0c.sh`, 5374634's kit with the tags moved and one step
added, about 23 minutes):
- The rules stage over all 83 stored archives was identical in both images.
- The declared-rules census gave 83/83 with the same scored device, rules verdict and metrics.
- The evaluation census differed on one private submission, `os_5dc1303bbb7eb941` (two-layer):
  T_quantinuum 114.844 -> 109.072. Production's own code gives the same difference
  (`eval_one.py`, with nothing mounted). The census tool replaces a device's physics with the
  release's, which drops the junction_cross gap-fills that design declares and the grader keeps.
  The tool predates declared physics. Not this change.
- Goal 1, Goal 3 and all 31 boards were identical. The C2LR reference bundle, the two-layer trap
  and the junction-cornered design graded as before.
- A race-track Cyclone program (Goal 3, surface3 `cyclone9_j`) was judged by the `cyclone` set:
  R26 fails 57 times in 6c2c076 and holds in 7136b0c.

Production smoke: `deploy-smoke-7136b0c` (quota 2, key revoked, token deleted) uploaded both kit
bundles privately to `surface3xz_mem@1`, as `os_d71928ec40b693f0` and `os_cd5abae37dc29061`. Both
passed 11/11 stages. No redraw (`qccd/viz` is unchanged).

The site got `rules/index.html` (that word's reading) and `debug/qccd-py.zip` (vocabulary.py); the
backup is `/root/qccd-site-backups/before-rules-reading-9ff9662-20261103.tgz`. `board/goal3/` went
live in qccd-2e's 45f27c4 build. Rollback is `*.bak-6c2c076`. qccd-28's bb144@2 image derives from
this one next.

**Deployed** 2026-11-03 01:49 UTC, `qccd-official:6c2c076` (Goal 3's loops get junction corners and
BB72's Goal 3 board is release 2; commits `a1614dd` and `6c2c076`, pushed to `compiler` and
`website/invitations`; the user approved it). `goal3_bb72_mem@2` is release 1 with one change:
its starter is the junction-corner twin, `conveyor96_96d_j` (`ring(98, 2, 96, corners="junction")`,
the same 192 slots and 96 docks). Release 1 keeps its board and its entries (none). A goal now
ranks only the newest release of each task (`OfficialService.goal_releases`), so Goal 3 shows
`@2`. That is the release the site's boards show (`list_boards`). Built ON THE DROPLET from
`qccd-official:5374634`, COPY only (`/root/img_6c2c076`): the image adds `qccd/official/service.py`
and the release's four files, and those five files equal `ctx.sha`. 98 layers: 5374634's 96 plus
two. The compose file is unchanged (grader 2g, 256 MB stack).

The census ran on a copy of the database (no network, volumes read-only):
- Goal 1 and all 30 existing boards were identical to 5374634's.
- On Goal 3, BB72's release changed from `@1` to `@2`, with no entries on either; the other
  seven releases were identical.
- The new board was empty.

The starter bundle graded eligible, 11/11, under the grader's limits: a 2g container, a 256 MB
stack and a 4 GB address space. It did so twice:
- in `qccd-official:14bba4f` (the same five files on f79b212), in 3057 s;
- in `qccd-official:6c2c076`, in 3049 s.

Both runs gave T_quantinuum 4867.379 ms, which is 405.6 ms a round over 12 rounds, the Goal 3
sweep's number. The bundle was made by a workspace compile of the starter, with each
instruction's `operating_point` left out. With them, a workspace bundle of BB72's starter is
about 100 MB, past the bundle's 64 MB limit, and `freeze_snapshot` refuses it. That holds for
either release, and readers meet it too. It is open. Rollback is `*.bak-5374634`.

**Deployed** 2026-11-03 00:56 UTC, `qccd-official:5374634` (the rule language reads a quoted name
given to a word as the thing of that name; commit `5374634`, pushed to `compiler` and
`website/invitations`; the user asked for it: "Fix the gap", then "Yes do that now"). The grader's
change is `443c829`: `occupancy("C3", t)` is the occupancy of site C3 (it read 0, the string's), a
place word given a name that names nothing refuses, and the join indexes key a thing and its quoted
name alike (`for all t in instants: position(i, t) != "S0"` had held vacuously). No shipped rule
passes a quoted name to a word, so only an entry's own declared rules could ever have read
differently. The rest of the range is not read by the grader: the Debug page (`qccd/debug`,
`qccd/site/debug`) and the recompiled Compilation examples. Built ON THE DROPLET from
`qccd-official:f79b212`, COPY only (`/root/qccd-5374634`): `qccd/`, `arch/` and `Compiler/bridge`
are the git archive, and all 777 files equal the image's. The compose file is unchanged (grader 2g,
256 MB stack). qccd-2e's Goal 3 image (`14bba4f`, BB72 release 2) derives from this one next.

Census before the switch (`census_5374634.sh`, f79b212's kit with the tags moved, about 24 minutes):
- the rules stage over all 81 stored archives was identical in both images;
- the evaluation census found no difference in 81/81;
- the declared-rules census gave 81/81 with the same scored device, rules verdict and metrics;
- Goal 1, Goal 3 and all 30 boards were identical;
- the C2LR reference bundle, the two-layer trap and the junction-cornered design graded as before.

Production smoke: `deploy-smoke-5374634` (quota 2, key revoked, token deleted) uploaded both kit
bundles privately to `surface3xz_mem@1`: `os_d9794a9c86304f5a` (junction-cornered design) and
`os_5dc1303bbb7eb941` (two-layer, under its own rules), eligible 11/11 in 16 s and 12 s. No redraw
(`qccd/viz` is unchanged). Rollback is `*.bak-f79b212`.

**Deployed** 2026-11-02 00:00 UTC, `qccd-official:f79b212` (junction corners; commit `f79b212`,
pushed to `compiler` and `website/invitations`; the user approved it). Ke Sun's report on lesson
A4: a square trap's corners are junctions, the traps stand only on its sides. `ring` and
`dual_loop` take `corners: "junction"`, and a bend (a bare junction where only two rails meet) is
passed by a loop's rotation, never stopped on (`Device.loop_slots`); a document without the key
reads as corner traps, so every stored design keeps its shape. The image also carries qccdc
`cd3efedbbc10`'s pin, but the image's own qccdc and qcheck are unchanged (the grader does not
compile). Built ON THE DROPLET from `qccd-official:bbffbb2`, COPY only (`/root/qccd-f79b212`):
`qccd/`, `arch/` and `Compiler/bridge` are the git archive, and all 743 files equal the image's.
The compose file is unchanged (grader 2g, 256 MB stack).

Census before the switch (`census_f79b212.sh`, bbffbb2's kit with the tags swapped, about 23
minutes):
- the rules stage over all 80 stored archives was identical in both images;
- the evaluation census found no difference in 80/80;
- the declared-rules census gave 80/80 with the same scored device, rules verdict and metrics;
- Goal 1, Goal 3 and all 30 boards were identical;
- the C2LR reference bundle and the two-layer trap graded exactly as under bbffbb2;
- every starter in the 30 releases (Goal 3's `ring(96, 2, 96)` included) expands byte-identically.

Two junction-cornered `surface3xz_mem@1` designs, made the way a reader makes one (a workspace
`construct`, a compile job with qccdc `cd3efedbbc10`, adopt, freeze), were graded in both images.
`ring(24, 2)` with trap sides compiles through the general router, which never turns the loop, and
grades eligible in both. `ring(18, 2, 16)` compiles in rotate mode, turning the loop through its
corners: it fails the rules stage in bbffbb2 and grades eligible, 11/11, in f79b212. Production
smoke: that second bundle, uploaded privately by `deploy-smoke-f79b212` (quota 2, key revoked),
`os_f71fdd2b42272960`, eligible 11/11 in 20 s. Rollback is `*.bak-bbffbb2`.

**Deployed** 2026-10-31 20:16 UTC, `qccd-official:bbffbb2` (an entry may declare the rules it
keeps; commit `bbffbb2`, pushed to `compiler` and `website/invitations`; the user approved it).
A bundle may carry `rules.json`, a rule set of its own. The grader judges the entry by that set
and reports `conformance`: which of the board's rules it keeps, and which physics numbers of its
own were used (`added`) or ignored. The physics lock no longer refuses a device's own numbers.
The board's numbers win, and a number the board lacks comes from the device and is listed. Every
ranking (leaderboard, goals, tracks) lists the entries that keep the board's rules and physics;
`?rules=all` lists every entry. Built ON THE DROPLET from `qccd-official:a9e8621`, COPY only
(`/root/qccd-bbffbb2`): `qccd/`, `arch/` and `Compiler/bridge` are the git archive, and all 731
files equal the image's. 88 layers: a9e8621's 84 plus four. The compose file is unchanged (grader
2g, 256 MB stack).

Census before the switch (`census_bbffbb2.sh`, read-only, no network, about 22 minutes):
- the rules stage over all 78 stored archives was identical in both images;
- the evaluation census found no difference in 78/78;
- `rules_flex_census.py` re-scored every stored device with the new merge and gave 78/78 with
  the same device, rules verdict and metrics; every old physics lock had passed;
- Goal 1, Goal 3 and all 30 boards were identical except for the new keys;
- the C2LR reference bundle graded exactly as it did under 84f109c;
- a two-layer trap (two junction layers, degree-5 junctions) graded eligible under rules of its
  own (`standard` less R20 and R21), with `conformance.board` false and its degree-5 and 6
  junction curves listed as added.

Production smoke: two private GHZ uploads by `deploy-smoke-bbffbb2` (quota 2, token deleted),
e.g. `os_038edd444993b27c`, eligible with no stage or metric difference. Rollback is
`*.bak-a9e8621`; that compose backup keeps the 2g grader. The live board pages (`board/`, its 13
boards, `goal1/`, `goal3/`) and `agentic/` were re-rendered from bbffbb2 with the live search
index and replaced in place. Each old-commit render had equalled its live page byte for byte.
Backup: `/root/qccd-site-backups/before-qccd16-bbffbb2-pages-20261031.tgz`.

**Deployed** 2026-10-30 23:02 UTC, `qccd-official:a9e8621` (Goal 3's BB72 and HGP58 boards;
commit `a9e8621`, pushed): `qccd-official:84f109c` plus the two releases
`goal3_bb72_mem@1` and `goal3_hgp58_mem@1` (goals/goal3/boards.py), and no code change. Built
ON THE DROPLET, COPY only (`/root/img_a9e8621`; every file in the image equals `ctx.sha`); 126
layers, 84f109c's 122 plus four. No grader code changed, so there was no census. The rehearsal
ran on a copy of the database (no network, volumes read-only): Goal 1, the 28 existing boards and
Goal 3's six releases were identical to 84f109c's.

The same switch raised the grader's limits. The BB72 starter bundle (`conveyor96_96d`, 13,761
instructions) did not grade at 1 GB: the Lean checker alone peaks at 1.04 GiB and the whole
grade at 1.595 GiB. The checker also aborts with "Stack overflow detected" under the default
8 MB stack, on a certificate of 192,027 moves. The grader's `mem_limit` and `memswap_limit` are
now 2g (the user approved 2g) and its `ulimits: stack` is 256 MB; the api, worker and sandbox
are unchanged. The grader takes one job at a time, and the sandbox only runs a Compiler-board
job the grader itself is grading, so a heavy grade and a sandbox job do not overlap. Under
exactly those limits (a 2g container, a 256 MB stack, RLIMIT_AS 4 GB as a job gets), both
starter bundles graded eligible in the image with every stage passed: HGP58 in 35 s, BB72 in
3011 s. That is inside the grader's flat 3600 s job limit, but with only ~10 minutes to spare.
`/root/img_a9e8621/grade_smoke_*_final.json` hold the reports. Rollback is `*.bak-84f109c`:
the compose file's backup restores the 1g grader.

**Goal 3's point pages** (2026-10-30). Every reference point on `board/goal3/` opens its own
studio page at `board/goal3/p/<code>/<point>.html`. goals/goal3/pages.py builds the pages from
the sweep's work folders. They are not in git: 207 pages, up to 390 MB of HTML each, 242 MB
gzipped. They are stored on the droplet ONLY as `<page>.html.gz` and served by
`/etc/nginx/snippets/qccd-goal3-pages.conf` (included from the site file):
`location ^~ /board/goal3/p/ { gzip_static always; gunzip on; }`. A browser that takes gzip gets
the stored file, and nginx unzips it for one that does not. The site file before the include
is `/root/qccd.academy.nginx.bak-20261030-203302-goal3pages`. A site deploy that extracts over
`/var/www/qccd.academy` keeps the pages; one that wipes `board/goal3/` drops them, and they are
rebuilt with `pages.py --gzip` from the sweep's `work/` folders.

**Deployed** 2026-10-30, `qccd-official:d89e184` (Goal 3; origin `fb83402`, the same change
re-parented): `qccd-official:2ac7e33` plus three things from the commit, everything else
unchanged. They are `qccd/official/service.py` (`GOALS["goal3"]`, `GET /v1/goals/goal3`: per fixed
code, each public entry's architecture family read from its device, its time per round over both
memories and its logical error rate per round; a release that names no `goal` stays in Goal 1),
`qccd/workspace/tasks.py` (`build_release(goal=)`) and the six releases
`goal3_{surface,color}{3,5,7}_mem@1` (goals/goal3/boards.py). Built ON THE DROPLET, COPY only
(`/root/img_d89e184`; every file in the image equals `ctx.sha`); 70 layers, `2ac7e33`'s 67 plus
three. No grader code changed, so no census; the rehearsal ran both images on a copy of the
database (no network, volumes read-only): Goal 1's board and all 18 earlier boards identical, and
a Goal 3 bundle (surface d=3 on grid 5x5) graded eligible with every stage passed (LER per round
2.31e-4 on Linux, 2.19e-4 on Windows, the same seed: the platforms sample differently). Production
smoke passed with that bundle, private, by a quota-1 uploader whose token was deleted. Rollback
`*.bak-2ac7e33`.

**Deployed** 2026-10-27 00:45 UTC, from commit `c0772fc` (pushed, also on `website/invitations`): the
grader reads the evaluation texts -- the noisy circuit is written by the noise model's text
(`qccd/evalset/library/qccd-noise@2.eval`), the metrics stage is `metrics.eval`, the device budget
is `board.eval`'s B1 and B2 -- and every studio page carries the evaluation. Derived from
`20a23a0` (`qccd/`, `arch/` and `Compiler/bridge` from `c0772fc`; the 625 files equal the git
archive; 59 layers, `20a23a0`'s 55 plus four), and built ON THE DROPLET: the derivation is COPY
only, and the desktop was at its commit limit, where Docker Desktop risks a hard reset. Rollback
`*.bak-20a23a0`. Before switching, a census over every stored submission ran the new code in the
current image (one-off container, volumes read-only, no network): on all 71, the device stage
and every metric equal the stored report, and on the 54 with a memory experiment the circuit is
the old extraction's qubit by qubit, every budget line to 1e-9 (`qccd/qec/legacy_extract.py` is
`20a23a0`'s extraction, renamed). Rehearsal in the new image on two stored submissions: every stage
and metric the same; a logical error rate is sampled again from the same circuit written in
another line order (rep3xz: 457 -> 463 errors in 50,000 shots, inside the stored interval), so no
stored report was regraded. Production smoke passed (GHZ, private, 38 s, no stage or metric
difference); `worker redraw` drew all 72 entry pages (0 failed). The page stamp is now
`62c6949104c61515` on the server and in every checkout (it hashes the text, line endings
normalized).

**Before that** 2026-10-26, from commit `20a23a0` (pushed, also on `website/invitations`): R4d's hold
clause (a switchless channel cannot hold a loaded site) and the waveform census in `hardware_report`.
Derived from `d41a6e5` (`qccd/`, `arch/` and `Compiler/bridge` from `20a23a0`; the 603 files equal
the git archive); 55 layers identical; rollback `*.bak-d41a6e5`; the page template is unchanged, so
no redraw. Before switching, the grader's device and rules stages were run over every stored bundle
with both images (one-off containers, volumes read-only): byte-identical on all 71, so no entry's
verdict depends on the change. Rehearsal and production smoke passed (GHZ, private).

**Before that** 2026-10-24 06:36 UTC, from commit `d41a6e5` (pushed, also on `website/invitations`):
hardware labels on an entry's page (every site, junction and ion named on the canvas, on by default,
the Labels button), `thin-provenance`, and arch files without a checkout path. Derived from
`751d443` (`qccd/`, `arch/` and `Compiler/bridge` from `d41a6e5`; `Compiler/ocaml` is unchanged, so
the image keeps qccdc `c774b87b677f`); 51 layers identical; rollback `*.bak-751d443`. The switch
waited for a running `bb72seq_mem` grade to finish. Rehearsal: smoke passed, and `thin-provenance
--apply` on a copy of an old production bundle regraded it eligible with no root served. Production:
smoke passed (GHZ, private, 18 s); `worker redraw` drew all 68 entry pages (0 failed, 9 min); the
dry run found 68 stored bundles, 67 to thin and none skipped, and `--apply` queued their 67
regrades (about 3.2 h of grading; the worker takes them in turn, and an entry keeps its board row
until its new report lands).

A regrade judges the stored program under today's rules, not the ones it was first graded under.
Twelve private deploy-smoke uploads (GHZ and BB144, 2026-09-23 to 10-20, compiled before strict
gate order and the current timing model) are now ineligible: R7, or qcheck's strict order. No
public entry changed. The worker was stopped after the first 16 regrades, when those flips showed,
and ran the rest under a watchdog that compared each regraded public entry with its report from
before (eligibility, rank value, every metric) and would have stopped it at the first difference;
all 49 came out identical, 55 of the 67 overall, and the queue drained at 10:11 UTC. Afterwards no
stored archive names a checkout path, and Goal 1 still lists 49 entries.

**Before that** 2026-10-22, from commit `751d443` (pushed, also on `website/invitations`): the Program
pane's Both view in two columns (hardware and circuit side by side on an entry's page) and `worker
redraw`. Same derivation (`qccd/` from `751d443`); 47 layers identical; rollback `*.bak-6012b17`;
rehearsal smoke passed and a rehearsal redraw drew its page. On production, `worker redraw` drew all
62 entry pages again from their archives (0 failed, no report changed).

**Before that** 2026-10-21 (late), from commit `6012b17` (pushed, also on `website/invitations`):
`bb90seq_mem@1` (one [[90,8,10]] block, Z then X, 180 ions; the tightest grade, ~2600-2700 s on the
droplet) completes Goal 1's curated codes, and `/v1/goals/goal1` carries `logical_qubits`, `ions`
and `ions_per_logical_qubit` for every entry and the FTL target (60 logical qubits within 2000 ions).
Same derivation as below (`qccd/` from `6012b17`); 47 layers identical; rollback `*.bak-82f95f2`.
Rehearsal smoke passed, and the queue was empty at the switch.

**Before that** 2026-10-21 (evening), from commit `82f95f2` (pushed, also on `website/invitations`):
Goal 1's other codes (`steanexz`, `shorxz`, `rep3xz`, `rep5xz`, `bb18xz` two-copy; `bb72seq` one block,
Z then X, 144 ions; `ldpc` decodes the BB and Steane ones), `/v1/goals/goal1` with each release's
ions, logical qubits and entries, and the studio template that shows the Learn panel only in the
tutorial. Derived from `d2da98d` (`qccd/` from `82f95f2`; outside it only `Compiler/ocaml` changed,
the rotate fix released as qccdc `b4a003dbb4ae`, byte-identical on the suite and the seeds, so the
image keeps `c774b87b677f`). 47 layers identical; rollback `*.bak-0b8678f`. Rehearsal smoke passed and
an entry page drawn there hides the Learn tab at 1600 and 1100 px. The three public boards were
regraded on production (`regrade surface3xz_mem@1` / `surface5xz_mem@1` / `surface7xz_mem@1`, 28
jobs) to redraw every entry page; the numbers were the same.

**Before that** 2026-10-21 (afternoon), from commit `0b8678f` (pushed, also on `website/invitations`):
- A leaderboard entry opens: `/submissions/<id>/page` (the studio page the grader draws after a
  passing grade, in a child of its own; served with CSP `sandbox`), `/files/<name>`, `/bundle.zip`.
- Rows carry `by`, every metric, the LER interval and the experiment; `GET /v1/goals/goal1` ranks
  every curated `qccd-noise@2` memory under 200 ions together by `ler_per_round_per_logical`.
- New releases `surface3xz_mem@1` (34 ions) and `surface7xz_mem@1` (194 ions).
- The worker's `artifacts` mount is writable (it keeps the pages): `docker-compose.prod.yml` changed.

The image is derived from `qccd-official:d2da98d` with `qccd/` from `0b8678f` (nothing outside
`qccd/` changed); its 47 layers are identical on both machines. Rollback: `.env.bak-d2da98d`,
`VERSION.bak-d2da98d`, `docker-compose.prod.yml.bak-d2da98d`. Rehearsed with the prod compose,
then the production smoke (operator `deploy-smoke-0b8678f`, quota 2, token deleted) passed with no
stage and no metric different, and every new door checked (page sandboxed, file, archive byte for
byte, 404 for a stranger, absent from Goal 1): GHZ `os_c7641ce0f9c24fe0`, and the 194-ion
surface-7 seed `os_3f43da41121a7780` (its 4.6 MB page drawn inside the 1 GB grader).

**Before that** 2026-10-21, from commit `d2da98d` (pushed, also on `website/invitations`):
- `qccd-noise@2` and `qccd-physics@2`: every number cited, every channel a Pauli channel for stim.
- Goal 1's board, `surface5xz_mem@1`: a Z and an X surface-5 memory side by side, 98 ions.
- A design entered on a board takes that board's physics (`board_device`).
- The compiler is `c774b87b677f`. Its new last fallback, split rounds, compiles 98-ion memories,
  and it is byte-identical on every program `e799ecf5a5cd` produced (77/77), so suite@1 was not
  re-pinned.

The image is derived from `qccd-official:db3e6fc`:
- `qccd/`, `arch/` and `Compiler/bridge` are the git archive of `d2da98d`;
- `qccdc_cli` is the published Linux `c774b87b677f` (sha256 `ed8838c6...`);
- qcheck is db3e6fc's (`e8acd6640fd3`, sha256 `923528c0...`).

The 45 layers are identical on both machines, and the previous deployment is in `.env.bak-db3e6fc`,
`VERSION.bak-db3e6fc` and `docker-compose.prod.yml.bak-db3e6fc`.

The local rehearsal and production agreed. The operator uploader was `deploy-smoke-d2da98d`
(quota 2, token deleted). Both private smoke tests matched their local reports, with no stage
and no metric different:
- GHZ, `os_b9a317a40d4cfee2`: eligible.
- The Goal 1 board's starter, `os_25336188e127741b`: eligible in about 23 s, at 5.2e-5 per round
  and 598 ms.

**Before that** 2026-10-21 07:57 UTC (00:57 PDT), from commit `db3e6fc` (pushed): the platform fixes
#15-#21 that the hillclimb PRs (#10-#14) prompted. The device stage fails a device over the
release's budget (`DEVICE.OVER_BUDGET`), counting what it declares about its own wiring at no
less than the deck's physics (#15); a move is charged split and merge for what it does -- the
class, a hop from a conveyor to a dead end, the chains -- whatever its class is called (#16,
#17); R22 labels a hop by its direction and a chord is not a spur (#18, #19); `verify()` judges
R19-R21 (#21); and the compiler is `e799ecf5a5cd`, which reads a device in one canonical order
(#20) and mirrors the new R22 labels. suite@1 was re-pinned for it (283ec95, measured in this
image: 100 valid / 0 wrong / 8 refused, T_jones median 1.78x, digest `303ed0d5...`).
The image was derived from `qccd-official:6ac56ad`: `rm` and `COPY` of `qccd/`, `arch/` and
`Compiler/bridge` from the git archive of `db3e6fc`, and `qccdc_cli` the published Linux
`e799ecf5a5cd` (sha256 `2b5f562e...`); qcheck is 6ac56ad's (sha256 `923528c0...`, `e8acd6640fd3`).
The 40 layers are identical on both machines. The previous deployment is in `.env.bak-6ac56ad`,
`VERSION.bak-6ac56ad` and `docker-compose.prod.yml.bak-6ac56ad`. Private smoke tests by the
operator uploader `deploy-smoke-db3e6fc` (quota 2, token deleted): GHZ `os_279a40d1b742be4e`
eligible, and the Compiler board `os_c91a6abb7a186f36` eligible in 473 s, 108 valid / 0 wrong /
8 refused of 116, speedup 1.0, ler_ratio 1.000, no public pair different from the baseline. The
local rehearsal gave the same (721 s).

**Before that** 2026-10-20 17:22 UTC (10:22 PDT), from commit `6ac56ad` (pushed): the proved
checker reads its input strictly -- a file missing a field the checker relies on, or with an
entry it cannot read (a move whose `t` is `20.0`, an op's qubit `0.5`), is REJECTED naming
what is wrong, where before `{}` was accepted as an empty programme and an unreadable move was
dropped (qcheck `e8acd6640fd3`, the version published for Windows and Linux the same day);
and `check_cert.py` checks a certificate's shape before reading it, so a malformed one is
`R10 FAILED` by name rather than a TypeError. Well-formed certificates, which is every one the
compiler writes, get the verdicts they got before, so suite@1 was not re-pinned. Compiler
`f88754a2fa71` is unchanged.

The image was derived from `qccd-official:e9bbf0b`: the Dockerfile's Lean stage verbatim, then
`rm` and `COPY` of `qccd/`, `arch/`, `Compiler/bridge` and `qcheck` (sha256 `923528c0…`);
`qccdc_cli` is e9bbf0b's (sha256 `3a11247f…`, the published Linux `f88754a2fa71`). The code
under `qccd/`, `arch/` and `Compiler/bridge` hashes the same as the git archive of `6ac56ad`;
the 34 layers are identical on both machines. The previous deployment is in
`.env.bak-e9bbf0b`, `VERSION.bak-e9bbf0b` and `docker-compose.prod.yml.bak-e9bbf0b`. Private
smoke tests by the operator uploader `deploy-smoke-6ac56ad` (quota 2, token deleted): GHZ
`os_dc4bbf2d0d94a0f7` eligible in 16 s, and the Compiler board `os_5a163b8811cfcbcd` eligible
in 444 s, 108 valid / 0 wrong / 8 refused of 116, speedup 1.0, ler_ratio 1.000, no public pair
different from the baseline. The local rehearsal gave the same (`os_eff78fb8ebdecfaa`, 642 s).

**Before that** 2026-10-20 07:00 UTC (00:00 PDT), from commit `e9bbf0b` (pushed): compiler
`f88754a2fa71` (built from `651f39c`), which takes a rule set (`qccdc --rules`) and without one
writes what `dbd13d8952f3` wrote: all 216 compiles of suite@1's public pairs (`compile` and
`rotate`) are byte-identical between the two, so suite@1 was not re-pinned. The grader now
fails a submission's semantics stage when `check_cert.py`'s per-qubit order check is not
`ok` (before, only O1, unrealised ops and O2 could fail it), and `check_cert.py` ties the
programme's transport to the certificate's, ion by ion and in order. qcheck `1c067263bdc9`
is unchanged.

The image was derived from `qccd-official:972d8bf`: the Dockerfile's OCaml stage verbatim,
then `rm` and `COPY` of `qccd/`, `arch/`, `Compiler/bridge` and `qccdc_cli`; qcheck is
972d8bf's (sha256 `4c78a9d5…`). Its `qccdc_cli` is the published Linux `f88754a2fa71` byte
for byte (sha256 `3a11247f…`); the suite files are identical to 972d8bf's; the 29 layers are
identical on both machines. The previous deployment is in `.env.bak-972d8bf`,
`VERSION.bak-972d8bf` and `docker-compose.prod.yml.bak-972d8bf`. Private smoke tests by the
operator uploader `deploy-smoke-e9bbf0b` (quota 2, token deleted): GHZ `os_0bd9e3e6c91a0cbf`
ok in 15 s, and the Compiler board `os_f1165eea3f41707f` eligible in 463 s, 108 valid /
0 wrong / 8 refused of 116, speedup 1.0, ler_ratio 1.000, no public pair different from the
baseline. The local rehearsal gave the same (`os_b22b2bf98b42f6f3`, 671 s).

**Before that** 2026-10-19 20:30 UTC, from commit `972d8bf` (pushed): compiler `dbd13d8952f3`,
which never changes the order of a qubit's gates, commuting or not (the user's decision of
2026-10-19), and whose conveyor sweeps greedily; `check_cert.py`'s R10 checks each qubit's
order from the program; and qcheck `1c067263bdc9`, whose order clause lost its commutation
exemption. suite@1 was re-pinned in `972d8bf`, measured in a rehearsal of this image: only the
three memory pairs on `ring144_24v` changed, and the reference still has 100 valid, 0 wrong and
8 refused. Production also gets the R10 work of 2026-10-18 (d5717e1, 80d4d71, b26eeca, acca452)
and the Linux-measured baseline of c6491e0, which the previous image predated.

The image was derived from `qccd-official:5b1a3f3`: the Dockerfile's OCaml AND Lean stages
verbatim, then `rm` and `COPY` of `qccd/`, `arch/`, `Compiler/bridge`, `qccdc_cli` and `qcheck`
(the previous derived images reused e70144e's qcheck; the strict order clause needed a new
one). Its `qccdc_cli` is the published Linux `dbd13d8952f3` byte for byte (sha256
`9897b5f6…`), its qcheck sha256 `4c78a9d5…`; the 24 layers are identical on both machines. The
previous deployment is in `.env.bak-5b1a3f3`, `VERSION.bak-5b1a3f3` and
`docker-compose.prod.yml.bak-5b1a3f3`. Private smoke tests by the operator uploader
`deploy-smoke-972d8bf` (quota 2, token deleted): GHZ `os_463dedd83cadfe37` ok in 16 s, and the
Compiler board `os_108ea475e6c5f306` eligible in 410 s, 108 valid / 0 wrong / 8 refused of 116,
speedup 1.0, ler_ratio 1.000, no public pair different from the baseline. The local rehearsal
gave the same (`os_c9fdff1a1274e4c2`). `smoke_test.py` must run from the checkout: from a git
archive it has no compiler for its local grade.

**Before that** 2026-10-18 03:23 UTC (2026-10-17 20:23 PDT), from commit `5b1a3f3` (pushed):
compiler `7265883d596f`, in which a barrier is a fence and a docked two-qubit gate is its own
gate. Every release from `35bf68427d9c` to `c7c535380bfb` compiled a two-qubit `barrier a,b`,
and any docked `cz`, in the conveyor as a CX. Production ran `f88a49f79af1`, which predates
them, so this deployment also brings what they added: R23 (no ion rests on a junction, in the
verifier and in the compiler), the barrier as a fence, and the race-track pass. The previous
deployment is in `.env.bak-f1e6273`, `VERSION.bak-f1e6273` and
`docker-compose.prod.yml.bak-f1e6273` for a rollback.

suite@1 was re-pinned in `5b1a3f3`, because the reference compiler's programs changed. The old
and new published compilers on its 216 compiles (108 public pairs, rotate and compile) are
byte-identical in rotate mode and differ on 41 compile runs. R23 changes 22 programs on
`ladder_2x72` and `ring144_24v`, `02bceb9117e7` finishes 8 that ended unrealised, the race track
compiles 3 on `h2_racetrack`, and `7265883d596f` itself changes none. The reference now has 100
valid, 0 wrong and 8 refused (it had 88, 0 and 20). Only `baseline.json` and `suite.json`
changed, so suite@1's digest is now `sha256:6624543e…`; every board's digest is unchanged.
suite@1's public leaderboard was empty.

The image was derived from `qccd-official:e70144e` again, the same way as `f1e6273`: the
Dockerfile's OCaml stage verbatim, then `rm` and `COPY` of `qccd/`, `arch/` and
`Compiler/bridge`. The OCaml stage was `CACHED` up to `dune build`, and its `qccdc_cli` is the
published Linux `7265883d596f`, byte for byte (sha256 `ea3d4d42…`). Checked: the 312 files
under `/opt/qccd/{qccd,arch,Compiler/bridge}` equal the `git archive` of `5b1a3f3`. Against
`f1e6273`'s image, exactly the 38 files git changed and `qccdc_cli` differ, and `qcheck` is
unchanged. The 18 layers are identical on both machines, and the first 13 are `e70144e`'s.
`git archive` on this Windows checkout writes CRLF (core.autocrlf), so the image's Python files
have CRLF line ends, as in `e70144e`'s and `f1e6273`'s. The suites and releases are marked
`-text` and keep their pinned bytes.

All checks were PRIVATE uploads by the operator uploader `deploy-smoke-5b1a3f3` (quota 2, its
token deleted), one set in a local rehearsal and one in production:

| check | rehearsal | production |
|---|---|---|
| GHZ starter, end to end | 11 s, `os_6dfa797b663dedda` | 9 s, `os_27bca510de26893f` |
| Compiler board, the starter compiler (= the reference), 116 pairs | 721 s, `os_d5c2c3b0f1f13e5a` | 425 s, `os_c4bce259b7d0bc7a` |

GHZ was eligible on both, with no stage or metric differences from the local grade. The
compiler board was ELIGIBLE on both: 108 valid, 0 wrong, 8 refused (all 8 hidden pairs valid),
speedup 1.0. Status and metrics equal `baseline.json` on all 108 public pairs. The LERs are
equal on only 3 of the 32 memory pairs, so `ler_ratio` is 0.992, not 1. Seeded sampling is
deterministic on each platform but differs between Windows, where the baseline is measured,
and Linux. The `e70144e` run (2026-09-29) showed the same thing. The rehearsal's and
production's 108 public records are identical, LERs included.

**Deployed before** 2026-10-05 16:36 UTC, from commit `f1e6273` (pushed): compiler `f88a49f79af1`, which
keeps one waveform per cycle (R22) on drawn designs too. Before it, the reference compiler in
the image put 15 R22 violations into `adder3` on an L-shaped path; now none. `VERSION` on the
server is the record of every deployment, including the two between this one and the next
paragraph (`2bc13ae`, `e70144e`). The previous one is in `.env.bak-e70144e`,
`VERSION.bak-e70144e` and `docker-compose.prod.yml.bak-e70144e` for a rollback.

This image was DERIVED from `qccd-official:e70144e`, not built clean. `python:3.14-slim` had
moved upstream, so a clean build would have recompiled every wheel (15 to 40 minutes) and
changed production's Python base with it, for a change of seven files. The derived image
replaces `qccd/`, `arch/` and `Compiler/bridge` with the `git archive` of the commit and
`qccdc_cli` with the one the Dockerfile's own OCaml stage builds from it; the base, the wheels
and `qcheck` are `e70144e`'s. Checked: every file under `/opt/qccd` hashed in both images
differs only in `qccdc_cli` (now byte-identical to the published Linux `f88a49f79af1`), the
five changed `qccd/workspace` files, and 30 stale `.pyc` files the old image carried; the 18
layers are identical on both machines; the suite's baseline stands, because the old and the
new published compilers give identical bytes on all 216 compiles of its public pairs. The
local rehearsal and the production smoke test (`os_f69559da338c9c99`, private, uploader
`deploy-smoke-f1e6273`, token deleted) were eligible with no stage or metric differences;
production took 20 s end to end. The next clean build pays for the wheels once.

Two traps this deployment met. Watch the build log for `CACHED` on the `wheels` stage and
cancel if it is not: the base tag moves without notice. And a script piped to
`ssh ... 'bash -s'` is cut short by the first `docker compose exec` in it, which reads the
rest of the script as its stdin: give those commands `</dev/null`.

**And before that** 2026-09-26 19:11 UTC (12:11 PDT), from commit `67703cb` (pushed). It carries
`3eea898`, in which the Lean checker computes a certificate's replay once instead of about
3,700 times. The specification, the soundness theorem and its axioms are unchanged. The
previous deployment (`259aba6`) is in `.env.bak-259aba6` and `VERSION.bak-259aba6` for a
rollback. All checks were PRIVATE uploads, never on a leaderboard:

| check | GHZ starter | BB [[144,12,12]] (the two-triangle design) |
|---|---|---|
| local rehearsal, end to end | 6 s | 16 s |
| the server, end to end | 9 s | 34 s |

Before this deployment, the BB grade on the server took about 8.5 minutes. Both were eligible
on both, with no stage or metric differences from the local grade. The BB local report came
from the old checker, so this also compares the two checker versions. The image's 13 layers
are identical on this machine and on the droplet; the image ids differ only because the two
image stores name images differently. The operator uploader `deploy-smoke-67703cb` (quota 2)
holds the private smoke submissions `os_2901e4026a976ff4` (GHZ) and `os_0909b51fd3c47007` (BB);
its token was deleted after use.

**Earlier** 2026-09-25 05:00 UTC (2026-09-24 22:00 PDT), from commit `259aba6` (pushed), which
adds the website's five boards to the GHZ starter: `bb144@1`, `rep9@1`, `five_qubit@1`,
`steane@1`, `surface17@1`. `VERSION` on the server records it; the previous deployment
(`10152b1`, 2026-09-23) is in `.env.bak-10152b1` for a rollback. The GHZ release is
byte-identical, so its digest and every earlier submission stand.

Checked before and after the switch, all as PRIVATE uploads (never on a leaderboard): the
GHZ smoke test in a local rehearsal and on the server, and a BB [[144,12,12]] design (a
drawn two-triangle device, 503.8 ms per round) in both. On the server the BB grade took
about 8.5 minutes end to end with the grader at 115 MiB peak (161 MiB in the rehearsal;
153 MB over the whole process tree on Windows), all ten stages passing and identical to the
local grade. No limit had to change.

The first uploader is `yezhuoyang` (50 uploads a day), whose token is in that person's
`~/.qccd/credentials.json`. Operator uploaders `deploy-smoke` (the 2026-09-23 GHZ check,
`os_d47f8b8542b1b207`) and `deploy-smoke-259aba6` (quota 2: `os_283ef695dd1e8f21` GHZ,
`os_eb92e18f75331375` BB) hold the private smoke submissions; their tokens were deleted
after use.

**Data** lives in Docker volumes: `qccd-official_data` (the SQLite database),
`qccd-official_artifacts` (uploaded archives, by digest) and `qccd-official_spool` (jobs in
flight). They are not backed up yet.

## Goal 3 tasks

Goal 3's final numbers are sampled by many people (docs/goal3-tasks.md is the contract;
`qccd/official/campaigns.py` the server side, `qccd/workspace/goal3tasks.py` the client). The
operator compiles every case centrally, in each gate set the family can compile to, and writes
a campaign manifest (`qccd.goal3_campaign.v1`) with one stim circuit and one kit (a zip) per
case and gate set (`gate_sets: {ms: {stim_sha256, kit}, rzz: {...}}`, and `gate_sets_refused`
saying why one is missing). Signed-in people claim shards in a gate set, run a kit's
`python run.py --seed S --shots N --result result.json` on their own computer with any decoder
they declare, and upload the result. The server keeps five tables, created on start if missing
(nothing existing changes): `campaigns` (the manifest as loaded), `campaign_cases` (each case
and how many seeds it has issued, one sequence across gate sets), `task_claims` (with their
gate set), `task_results` (every upload, accepted or rejected with why, with its gate set,
decoder and variant) and `decoder_sources` (a custom decoder's file or pip requirement, kept by
SHA-256 and never run).

A **variant** is (gate set, decoder name, version, canonical config) -- plus, for a decoder the
project does not ship, its source's SHA-256 -- and is pooled, judged and finished on its own.
A case's **reference** variant is ms with the manifest's decoder, the same name and config at any
version; the case's status is the reference variant with the most shots.

| endpoint | who |
|---|---|
| `GET /official/v1/campaigns`, `/v1/campaigns/<cid>`, `/v1/campaigns/<cid>/cases/<code>/<point>`, `/v1/campaigns/<cid>/results` | anyone: the campaigns with counts (and `reached`: unfinished cases whose results reached the target, waiting only for more people); the manifest and every case's status with its variants; one case with EVERY result (the record: who, when, gate set, decoder, seed, shots, errors, verdict); every result of the campaign, newest first |
| `GET /official/v1/campaigns/<cid>/kits/<code>/<point>.zip?gate_set=ms` | anyone: the case's kit in that gate set, served only when its SHA-256 is the manifest's |
| `GET /official/v1/campaigns/<cid>/cases/<code>/<point>/variants/<vid>.zip` | anyone: a variant's reproduction zip (its gate set's kit, a custom decoder's file or `decoder-requirements.txt`, and `REPRODUCE.md`: whose code it is, who submitted which seed, the command for each), built once and kept under `<artifacts>/variant_zips/` |
| `GET /official/v1/decoder-sources/<sha256>` | anyone: a custom decoder's source as uploaded |
| `POST /official/v1/campaigns/<cid>/claim` `{case?, gate_set?}`, `/results` `{result}`, and many at once: `/claims` `{gate_set?, cases?}`, `/results/batch` `{results, sources?}` (docs/goal3-tasks.md, Many at once) | a person's key (`qccd login`), the site's grant of purpose `tasks` in the body (the Tasks page), or an operator token (`add-uploader`, credited to its name) |

No limit on the claims a person holds open since 2026-12-22 (20 until 2026-12-05, then 500 by
`QCCD_TASK_MAX_OPEN_CLAIMS`, which the service no longer reads). Claims and results a day are not limited since
2026-12-12 (until then 1,000 of each in any 24 hours, `QCCD_TASK_CLAIMS_PER_DAY` and
`QCCD_TASK_RESULTS_PER_DAY`, which the service no longer reads). A result body is at most 3 MB (a
custom decoder's file, at most 1 MB, rides along; nginx allows 64 MB); a batch holds at most 500
cases or results, its body at most about 11 MB. A
claim reserves its seed for 24 hours; a seed is never issued twice, so a late result is still
accepted.

**Loading a campaign.** The api reads kits from `/kits`, which `docker-compose.prod.yml` binds
read-only from `/opt/qccd-official/kits/` (`QCCD_OFFICIAL_KITS`; without it, `<artifacts>/kits`).
A kit goes at `kits/<campaign>/<its kit.url without the leading kits/>` -- the Goal 3 page's own
`kits/` folder, copied under the campaign's id -- with the manifest beside them:

```bash
cd /opt/qccd-official
mkdir -p kits/goal3-4ms@1 && tar -x -C kits/goal3-4ms@1 -f <kits.tar>      # <code>/<point>*.zip + manifest.json
docker compose -f docker-compose.prod.yml run --rm api \
    python -m qccd.official.service add-campaign /kits/goal3-4ms@1/manifest.json
```

It prints the campaign, its number of cases and `kits_missing` (`<case> <gate set>` of every kit
not there yet: the claim still names the manifest's `kit.url` on the Goal 3 page, which a client
tries next). The command refuses a manifest that breaks the schema (an unknown gate set, a case
without ms, a gate set both offered and refused, two kits at one URL), a case whose
`rules_failed` is not empty, `min_contributors` below 2, and any change to a campaign already
loaded: a new compile is a new campaign id. Loading the same manifest again changes nothing. A
kit replaced by a file with another hash is refused to every downloader (409 `kit_mismatch`)
until the right one is back.

**Closing a campaign.** When a campaign's model is replaced (as `goal3-6ms@1` was by `goal3-paper@1` on
2026-12-01), close it; it takes no new claims (409 `campaign_closed`, with the reason), a seed already
claimed still takes its result, and its record stays readable. Every reader (`/v1/campaigns`, the Goal 3
page, `qccd tasks`) shows that it is closed and why, and picks the newest open campaign instead. Closing
again changes nothing.

```bash
docker compose -f docker-compose.prod.yml exec -T api     python -m qccd.official.service close-campaign <cid> --reason "<why, at most 1000 characters>"
```

**Reading a disputed case.** `GET /official/v1/campaigns/<cid>/cases/<code>/<point>` lists the
case's `variants` (each with its status, rate, contributors, `disagreeing` and `zip`) and every
result with `status`, `reasons`, `by`, `at`, `gate_set`, `decoder`, `variant`, `seed`, `shots`,
`errors`, the uploaded JSON (versions, platform, seconds) and, for accepted ones, `agreement`:
`agrees`, `disagrees` (its own 95% interval misses the interval of all the others of its variant
pooled) or `untested` (those hold fewer than 50 errors and fewer than max_shots/10 shots).
Compare the disagreeing results' `versions` and `platform` with the rest, and rerun their seeds
from the variant's zip (`REPRODUCE.md` has each command): stim's samples are reproducible for one
seed, one stim version and one machine architecture. Nothing is deleted; a result found wrong is
answered by a new campaign or by the operator's note, never by an edit. A custom decoder's code
is the participant's: read it before running it.

**The site's grant.** The browser's Tasks page asks the accounts service for a grant of purpose
`tasks` (`POST /api/leaderboard/grant {purpose: "tasks"}`, `qccd/site/comments_api.py`). Deploy
that file to the site and restart `qccd-comments` before the page goes live; until then the
site answers 400 for that purpose, and the command line (account keys) works regardless.

## Roles and limits

| service | may | may not | limits in production |
|---|---|---|---|
| `api` | accept authenticated uploads, serve status, reports, leaderboards | run the toolchain; accept client verdicts, scores or profiles | 256 MB, 0.5 CPU, loopback port |
| `worker` | claim queued jobs, stage bundles into the spool, record reports | run the toolchain; reach any network | 256 MB, 0.5 CPU, no network |
| `grader` | grade spooled bundles with the reference evaluator | reach any network; see any credential or the database | 2 GB (1 GB until 2026-10-30), a 256 MB stack, 1 CPU, no network, read-only root, 128 pids |

All three drop every capability and run with `no-new-privileges` as an unprivileged user.
Inside the grader, the evaluator runs each external tool as a subprocess with its own
timeout and address-space limit (`qccd/workspace/procs.py`). Containers reduce the attack
surface; they are not a proof of isolation. Kernel escapes, resource exhaustion inside the
limits, and bugs in the checkers themselves remain risks.

## What was tested, and what was not

- **The development code paths** (Windows 11): SQLite with the inline grader,
  `tests/test_official.py`. This covers authenticated upload, fail-closed auth, the
  loopback-only development token, wrong-task and tampered archives, idempotent resubmission,
  private visibility, regrades that keep history, the HTTP API, and local-versus-server
  parity.
- **The image and the production compose file** (Docker 27.5, 2026-09-22). A local rehearsal
  ran `smoke_test.py`: the server graded a private upload eligible, all ten stages passed,
  and it agreed with the local report with no stage or metric differences. Peak memory was
  87 MB for the grader, 36 MB for the worker and 43 MB for the api. The first container run
  found a bug and fixed it: a Lean stage under the grader's inherited address-space limit
  could not start.
- **Not run:** the PostgreSQL path (`docker-compose.yml`, `FOR UPDATE SKIP LOCKED`).

**Image `ca1d0c9`, campaigns `goal3-paper-helios@1` and `goal3-ladder-helios@2`** 2026-12-30, on the maintainer's word (the
Goal 3 page is to show Helios compiled by its validated scheduler, and its cases are to be sampled by contributors). The
image, 21:19 UTC: a campaign may be a `revision` (cases of a loaded campaign compiled again), and a leaking case's shard may
be drawn by ScaLERQEC as well as by Clifft. Derived from `qccd-official:bfd7f8c` on the droplet, COPY of
`qccd/official/campaigns.py` at `ca1d0c9d`. `goal3-paper-helios@1`: Helios's five cases of `goal3-paper@11`, MS and RZZ, ten
kits, built at `ca1d0c9d`, seed base 20261230, manifest file sha256 `78beaf30...f51f`. `goal3-ladder-helios@2`: their noise
runs, 65 cases in MS, built at `5e6ed8d2`, seed base 20261231, manifest file sha256 `fc87fb78...899d`. Both are listed under
`?kind=all`, not by default. Rehearsed on copies of the database (`/root/qccd-helios-rev1/rev1.log`, `rev2.log`); after the
switch every one of the 18 campaigns read as before. With them 23 site files, built at `df226827`: the Goal 3 page and its
Tasks page, the noise runs' data, five point pages and their kits, and the Debug page's rule sets. To go back to the image:
`.env.bak-bfd7f8c` and `VERSION.bak-bfd7f8c` in `/opt/qccd-official`; the database before the switch and before the campaigns
is `/root/qccd-helios-rev1/official-before-ca1d0c9.db` and `official-before-rev1.db`; the 13 site files that were replaced are
in `/root/qccd-site-backups/before-helios-rev1-20261230.tgz`. The image before knows no revision, so a way back past the
campaigns needs the database from before them, and loses the results submitted since.
