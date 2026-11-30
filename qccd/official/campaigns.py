"""Goal 3 as shared tasks: campaigns, claims, results and their pooling (docs/goal3-tasks.md).

A CAMPAIGN is one fixed set of cases the operator compiled (`add-campaign <manifest.json>`); its
manifest never changes once loaded.  A person signed in on qccd.academy CLAIMS a shard of a case
(one seed, reserved for them for 24 hours), samples it with the case's kit on their own computer
and uploads the RESULT.  The server checks the result against the kit and the claim, keeps it
whether it is accepted or not (the record), and pools a case's accepted results:

    rate        errors / shots, with Wilson's 95% interval (qccd.qec.decode.wilson)
    per round   1 - (1 - rate)^(1/rounds) (qccd.qec.decode.per_round), the interval likewise
    agreement   a result DISAGREES when its own 95% interval does not overlap the interval of
                every other accepted result pooled -- tested once those others hold at least
                50 errors or a tenth of the case's max_shots
    status      finished   the target is reached (errors or max_shots), at least
                           min_contributors different people contributed, and none disagrees
                disputed   some result disagrees (the operator looks; nothing is deleted)
                unfinished otherwise

Seeds are `seed_base * 1000000 + n` for the case's n-th shard: a claim takes the next n of its
case and an n is never issued twice, so a seed is never reused within a case (an expired
claim's seed is simply never issued again).

Who may write: an account key (`Authorization: Bearer`, from signing a workspace in), a browser
grant of purpose "tasks" in the body, or an operator's upload token (credited to its own name).
Reading is open.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import time
from pathlib import Path

__all__ = ["CampaignsMixin", "check_manifest", "ManifestError", "CAMPAIGN_SCHEMA", "RESULT_SCHEMA",
           "CLAIM_TTL_S", "MAX_OPEN_CLAIMS", "CLAIMS_PER_DAY", "RESULTS_PER_DAY"]

CAMPAIGN_SCHEMA = "qccd.goal3_campaign.v1"
RESULT_SCHEMA = "qccd.goal3_result.v1"
#: a claim reserves its seed for its person for this long
CLAIM_TTL_S = 24 * 3600
#: per person: open (unexpired, unused) claims at once, claims and results in the last 24 hours
MAX_OPEN_CLAIMS = int(os.environ.get("QCCD_TASK_MAX_OPEN_CLAIMS", "20"))
CLAIMS_PER_DAY = int(os.environ.get("QCCD_TASK_CLAIMS_PER_DAY", "200"))
RESULTS_PER_DAY = int(os.environ.get("QCCD_TASK_RESULTS_PER_DAY", "200"))
#: when the rest of a case's results are enough to judge one result against
AGREE_MIN_ERRORS = 50
AGREE_MIN_SHOTS_FRACTION = 10
SEED_STRIDE = 1_000_000

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@+-]{0,63}")
_HEX64 = re.compile(r"[0-9a-f]{64}")


class ManifestError(ValueError):
    pass


def _now() -> float:
    return time.time()


def _canon(doc) -> str:
    return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _sha(doc) -> str:
    return hashlib.sha256(_canon(doc).encode("utf-8")).hexdigest()


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def check_manifest(m) -> dict:
    """A campaign manifest (`qccd.goal3_campaign.v1`) as the contract states it, or ManifestError
    naming the first thing wrong."""
    def need(ok, msg):
        if not ok:
            raise ManifestError(msg)
    need(isinstance(m, dict), "the manifest must be a JSON object")
    need(m.get("schema") == CAMPAIGN_SCHEMA, f"schema must be {CAMPAIGN_SCHEMA!r}")
    need(isinstance(m.get("id"), str) and _NAME.fullmatch(m["id"]),
         "id must be a short name of letters, digits and _ . @ + - (e.g. goal3-4ms@1)")
    for k in ("title", "created"):
        need(isinstance(m.get(k), str) and m[k].strip(), f"{k} must be a non-empty string")
    for k in ("source", "model"):
        need(isinstance(m.get(k), dict), f"{k} must be an object")
    sb = m.get("seed_base")
    need(_is_int(sb) and sb > 0 and sb * SEED_STRIDE + SEED_STRIDE - 1 < 2 ** 63,
         "seed_base must be a positive integer small enough that seed_base * 1000000 + n fits 63 bits")
    cases = m.get("cases")
    need(isinstance(cases, list) and cases, "cases must be a non-empty list")
    seen = set()
    for i, c in enumerate(cases):
        where = f"cases[{i}]"
        need(isinstance(c, dict), f"{where} must be an object")
        code, point = c.get("code"), c.get("point")
        need(isinstance(code, str) and _NAME.fullmatch(code) and isinstance(point, str) and _NAME.fullmatch(point),
             f"{where}: code and point must be short names (letters, digits, _ . @ + -)")
        need(c.get("id") == f"{code}/{point}", f"{where}: id must be <code>/<point> ({code}/{point})")
        need(c["id"] not in seen, f"{where}: the case {c['id']} appears twice")
        seen.add(c["id"])
        where = f"case {c['id']}"
        for k in ("family", "release", "rule_set"):
            need(isinstance(c.get(k), str) and c[k], f"{where}: {k} must be a non-empty string")
        need(_is_int(c.get("rounds")) and c["rounds"] >= 1, f"{where}: rounds must be a positive integer")
        need(_is_int(c.get("ions")) and c["ions"] >= 1, f"{where}: ions must be a positive integer")
        need(c.get("T_round_ms") is None or _is_num(c["T_round_ms"]), f"{where}: T_round_ms must be a number")
        need(isinstance(c.get("rules_failed"), list), f"{where}: rules_failed must be a list")
        need(not c["rules_failed"], f"{where}: its program breaks {c['rules_failed']}: a case is published only "
                                    "when its program holds every rule of its family's set")
        d = c.get("decoder")
        need(isinstance(d, dict) and isinstance(d.get("name"), str) and d["name"]
             and isinstance(d.get("config", {}), dict), f"{where}: decoder must be {{name, label, config}}")
        need(isinstance(c.get("stim_sha256"), str) and _HEX64.fullmatch(c["stim_sha256"]),
             f"{where}: stim_sha256 must be 64 lowercase hex digits")
        kit = c.get("kit")
        need(isinstance(kit, dict), f"{where}: kit must be {{url, sha256, bytes}}")
        url = kit.get("url")
        need(isinstance(url, str) and url and not url.startswith("/") and "://" not in url and "\\" not in url
             and ".." not in url.split("/"), f"{where}: kit.url must be a relative path (to /board/goal3/)")
        need(isinstance(kit.get("sha256"), str) and _HEX64.fullmatch(kit["sha256"]),
             f"{where}: kit.sha256 must be 64 lowercase hex digits")
        need(_is_int(kit.get("bytes")) and kit["bytes"] >= 0, f"{where}: kit.bytes must be a byte count")
        t = c.get("target")
        need(isinstance(t, dict), f"{where}: target must be {{errors, max_shots, shard_shots, min_contributors}}")
        for k in ("errors", "max_shots", "shard_shots"):
            need(_is_int(t.get(k)) and t[k] >= 1, f"{where}: target.{k} must be a positive integer")
        need(t["shard_shots"] <= t["max_shots"], f"{where}: target.shard_shots exceeds target.max_shots")
        need(_is_int(t.get("min_contributors")) and t["min_contributors"] >= 2,
             f"{where}: target.min_contributors must be at least 2 (a case is published only when two "
             "different people's results agree)")
    return m


def _interval(errors: int, shots: int, rounds: int) -> dict:
    from ..qec.decode import per_round, wilson
    rate = errors / shots if shots else None
    lo, hi = wilson(errors, shots)
    return {"per_shot": rate, "lo": lo, "hi": hi,
            "per_round": per_round(rate, rounds) if rate is not None else None,
            "per_round_lo": per_round(lo, rounds), "per_round_hi": per_round(hi, rounds)}


def pool(case: dict, results: list) -> dict:
    """A case's status from its ACCEPTED results (each {id, person, by, shots, errors}): the pooled
    rates with their intervals, the contributors, each result's agreement with the rest, and
    finished / disputed / unfinished."""
    from ..qec.decode import wilson
    t, rounds = case["target"], int(case["rounds"])
    shots = sum(r["shots"] for r in results)
    errors = sum(r["errors"] for r in results)
    agreement, disagree = {}, []
    for r in results:
        s_o, e_o = shots - r["shots"], errors - r["errors"]
        if e_o < AGREE_MIN_ERRORS and s_o * AGREE_MIN_SHOTS_FRACTION < t["max_shots"]:
            agreement[r["id"]] = "untested"
            continue
        lo, hi = wilson(r["errors"], r["shots"])
        olo, ohi = wilson(e_o, s_o)
        if hi < olo or lo > ohi:
            agreement[r["id"]] = "disagrees"
            disagree.append(r["id"])
        else:
            agreement[r["id"]] = "agrees"
    people, names = [], []
    for r in results:
        if r["person"] not in people:
            people.append(r["person"])
            names.append(r["by"])
    reached = errors >= t["errors"] or shots >= t["max_shots"]
    status = ("disputed" if disagree else
              "finished" if reached and len(people) >= t["min_contributors"] else "unfinished")
    return {"status": status, "shots": shots, "errors": errors, "rate": _interval(errors, shots, rounds),
            "rounds": rounds, "contributors": names, "accepted": len(results), "agreement": agreement,
            "disagreeing": disagree, "target": t,
            "progress": {"errors": errors / t["errors"], "shots": shots / t["max_shots"],
                         "contributors": len(people), "target_reached": reached}}


class CampaignsMixin:
    """`OfficialService` methods for Goal 3's campaigns (tables `campaigns`, `campaign_cases`,
    `task_claims`, `task_results` in db.py)."""

    kits_dir: Path

    # ------------------------------------------------------------------ the operator

    def add_campaign(self, manifest: dict) -> dict:
        """Load a campaign.  The same manifest again changes nothing; a different one under an
        existing id is refused (a new compile is a new campaign)."""
        from .service import OfficialError
        try:
            m = check_manifest(manifest)
        except ManifestError as e:
            raise OfficialError("bad_manifest", str(e), 422) from None
        digest = _sha(m)
        old = self.db.one("SELECT manifest_sha256 FROM campaigns WHERE id=?", (m["id"],))
        if old is not None:
            if old["manifest_sha256"] != digest:
                raise OfficialError("campaign_exists", f"the campaign {m['id']} exists with another manifest: a "
                                    "campaign never changes once loaded; a new compile is a new campaign (new id)", 409)
            return {"campaign": m["id"], "cases": len(m["cases"]), "added": False, "manifest_sha256": digest}
        with self.db.tx() as db:
            db.execute("INSERT INTO campaigns(id, title, manifest, manifest_sha256, created_at) VALUES(?,?,?,?,?)",
                       (m["id"], m["title"], _canon(m), digest, _now()))
            for i, c in enumerate(m["cases"]):
                db.execute("INSERT INTO campaign_cases(campaign, case_id, position, spec, spec_sha256, shards) "
                           "VALUES(?,?,?,?,?,0)", (m["id"], c["id"], i, _canon(c), _sha(c)))
        return {"campaign": m["id"], "cases": len(m["cases"]), "added": True, "manifest_sha256": digest}

    # ------------------------------------------------------------------ reading (open)

    def _campaign(self, cid: str) -> dict:
        from .service import OfficialError
        row = self.db.one("SELECT * FROM campaigns WHERE id=?", (str(cid),))
        if row is None:
            raise OfficialError("unknown_campaign", f"no campaign {cid!r}", 404)
        return {**row, "manifest": json.loads(row["manifest"])}

    def _case(self, cid: str, case_id: str) -> dict:
        from .service import OfficialError
        row = self.db.one("SELECT * FROM campaign_cases WHERE campaign=? AND case_id=?", (str(cid), str(case_id)))
        if row is None:
            raise OfficialError("unknown_case", f"the campaign {cid} has no case {case_id!r}", 404)
        return {**row, "spec": json.loads(row["spec"])}

    def _accepted(self, cid: str, case_id: str | None = None) -> dict:
        where, args = "campaign=? AND status='accepted'", [cid]
        if case_id is not None:
            where += " AND case_id=?"
            args.append(case_id)
        out: dict = {}
        for r in self.db.all(f"SELECT id, case_id, person, person_name, shots, errors FROM task_results "
                             f"WHERE {where} ORDER BY created_at, id", args):
            out.setdefault(r["case_id"], []).append({"id": r["id"], "person": r["person"], "by": r["person_name"],
                                                     "shots": int(r["shots"]), "errors": int(r["errors"])})
        return out

    def _statuses(self, cid: str) -> list:
        acc = self._accepted(cid)
        cases = self.db.all("SELECT case_id, spec, shards FROM campaign_cases WHERE campaign=? ORDER BY position",
                            (cid,))
        out = []
        for c in cases:
            spec = json.loads(c["spec"])
            out.append({"case": spec, "shards_issued": int(c["shards"]), **pool(spec, acc.get(c["case_id"], []))})
        return out

    def campaigns(self) -> dict:
        out = []
        for row in self.db.all("SELECT id, title, manifest_sha256, created_at FROM campaigns ORDER BY created_at DESC"):
            counts = {"finished": 0, "unfinished": 0, "disputed": 0}
            st = self._statuses(row["id"])
            for s in st:
                counts[s["status"]] += 1
            out.append({"id": row["id"], "title": row["title"], "created_at": row["created_at"],
                        "manifest_sha256": row["manifest_sha256"], "cases": len(st), "counts": counts})
        return {"campaigns": out}

    def campaign(self, cid: str) -> dict:
        c = self._campaign(cid)
        cases = []
        for s in self._statuses(c["id"]):
            spec = s.pop("case")
            cases.append({"id": spec["id"], **s})
        return {"campaign": c["id"], "manifest": c["manifest"], "manifest_sha256": c["manifest_sha256"],
                "cases": cases}

    def _record(self, row: dict) -> dict:
        return {"id": row["id"], "campaign": row["campaign"], "case": row["case_id"], "status": row["status"],
                "reasons": json.loads(row["reasons"] or "[]"), "by": row["person_name"], "seed": row["seed"],
                "shots": row["shots"], "errors": row["errors"], "created_at": row["created_at"],
                "result": json.loads(row["result"])}

    def case_record(self, cid: str, case_id: str) -> dict:
        """One case: its status, and EVERY result uploaded for it, accepted or not, oldest first."""
        c = self._case(self._campaign(cid)["id"], case_id)
        accepted = self._accepted(c["campaign"], c["case_id"]).get(c["case_id"], [])
        st = pool(c["spec"], accepted)
        rows = self.db.all("SELECT * FROM task_results WHERE campaign=? AND case_id=? ORDER BY created_at, id",
                           (c["campaign"], c["case_id"]))
        results = []
        for r in rows:
            rec = self._record(r)
            if rec["status"] == "accepted":
                rec["agreement"] = st["agreement"].get(rec["id"])
            results.append(rec)
        now = _now()
        open_claims = self.db.one("SELECT COUNT(*) AS n FROM task_claims WHERE campaign=? AND case_id=? AND "
                                  "used_at IS NULL AND expires_at>?", (c["campaign"], c["case_id"], now))
        return {"campaign": c["campaign"], "case": c["spec"], "shards_issued": int(c["shards"]),
                "open_claims": int(open_claims["n"]), **st, "results": results}

    def campaign_results(self, cid: str, limit: int = 500) -> dict:
        """Every result of a campaign, newest first -- also those naming a case it does not have."""
        c = self._campaign(cid)
        n = self.db.one("SELECT COUNT(*) AS n FROM task_results WHERE campaign=?", (c["id"],))
        rows = self.db.all("SELECT * FROM task_results WHERE campaign=? ORDER BY created_at DESC, id LIMIT ?",
                           (c["id"], max(1, min(int(limit), 2000))))
        return {"campaign": c["id"], "total": int(n["n"]), "results": [self._record(r) for r in rows]}

    # ------------------------------------------------------------------ the kits

    def kit_path(self, cid: str, case_id: str) -> Path:
        """A case's kit as the operator put it in the kits directory (<kits>/<campaign>/<code>/<point>.zip),
        served only when its SHA-256 is the manifest's."""
        from .service import OfficialError
        c = self._case(self._campaign(cid)["id"], case_id)
        spec = c["spec"]
        p = Path(self.kits_dir) / c["campaign"] / spec["code"] / f"{spec['point']}.zip"
        if not p.is_file():
            raise OfficialError("no_kit", f"this server holds no kit for {case_id} yet; the manifest's "
                                f"kit.url ({spec['kit']['url']}, on the Goal 3 page) is the other place", 404)
        st = p.stat()
        cache = self.__dict__.setdefault("_kit_sha", {})
        key = (str(p), st.st_size, st.st_mtime_ns)
        if key not in cache:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            cache[key] = h.hexdigest()
        if cache[key] != spec["kit"]["sha256"]:
            raise OfficialError("kit_mismatch", f"the kit this server holds for {case_id} is not the campaign's "
                                "(its SHA-256 differs from the manifest's): the operator must replace it", 409)
        return p

    # ------------------------------------------------------------------ who writes

    def task_person(self, token: str | None, client_host: str | None, grant) -> dict:
        """The person a claim or result is credited to: an account key's account, an operator token's
        own name, or the account a site grant of purpose "tasks" names."""
        from .accounts import GrantError, verify_grant
        from .service import OfficialError
        if token:
            up = self.authenticate(token, client_host)
            if up.get("kind") == "account" and up.get("account_id"):
                return {"id": up["account_id"], "name": up.get("account_name") or up["name"], "uploader": up["id"]}
            return {"id": "uploader:" + up["id"], "name": up["name"], "uploader": up["id"]}
        if grant is None:
            raise OfficialError("unauthorized", "sign in: an account key (qccd login) or the site's grant of purpose "
                                "'tasks' is required", 401)
        try:
            acct = verify_grant(grant, purpose="tasks")
        except GrantError as e:
            raise OfficialError(e.code, str(e), e.status) from None
        return {"id": acct["id"], "name": acct["name"], "uploader": None}

    # ------------------------------------------------------------------ claims

    def claim_task(self, cid: str, person: dict, case_id: str | None = None) -> dict:
        """A shard for this person: one seed of a case, reserved for 24 hours.  Without a case, the
        unfinished case that most needs one -- the fewest contributors, then the fewest shots (each
        counting the claims still open on it) -- never one the person already holds an open claim on."""
        from .service import OfficialError
        camp = self._campaign(cid)
        now = _now()
        n_open = self.db.one("SELECT COUNT(*) AS n FROM task_claims WHERE person=? AND used_at IS NULL AND "
                             "expires_at>?", (person["id"], now))["n"]
        if n_open >= MAX_OPEN_CLAIMS:
            raise OfficialError("rate_limited", f"you hold {n_open} open claims (at most {MAX_OPEN_CLAIMS}): "
                                "submit or let some expire first", 429)
        n_day = self.db.one("SELECT COUNT(*) AS n FROM task_claims WHERE person=? AND created_at>?",
                            (person["id"], now - 86400))["n"]
        if n_day >= CLAIMS_PER_DAY:
            raise OfficialError("rate_limited", f"at most {CLAIMS_PER_DAY} claims a day per person", 429)
        mine = {r["case_id"] for r in self.db.all(
            "SELECT case_id FROM task_claims WHERE campaign=? AND person=? AND used_at IS NULL AND expires_at>?",
            (camp["id"], person["id"], now))}
        statuses = {s["case"]["id"]: s for s in self._statuses(camp["id"])}
        if case_id is not None:
            c = self._case(camp["id"], case_id)
            if statuses[c["case_id"]]["status"] == "finished":
                raise OfficialError("case_finished", f"{case_id} is finished: it needs no more shards", 409)
        else:
            pending: dict = {}
            for r in self.db.all("SELECT case_id, person, shots FROM task_claims WHERE campaign=? AND "
                                 "used_at IS NULL AND expires_at>?", (camp["id"], now)):
                p = pending.setdefault(r["case_id"], {"people": set(), "shots": 0})
                p["people"].add(r["person"])
                p["shots"] += int(r["shots"])
            acc = self._accepted(camp["id"])
            best = None
            for pos, (cid_, s) in enumerate(statuses.items()):
                if s["status"] != "unfinished" or cid_ in mine:
                    continue
                p = pending.get(cid_, {"people": set(), "shots": 0})
                people = {r["person"] for r in acc.get(cid_, [])} | p["people"]
                key = (len(people), s["shots"] + p["shots"], pos)
                if best is None or key < best[0]:
                    best = (key, cid_)
            if best is None:
                raise OfficialError("nothing_to_claim", "no unfinished case needs a shard from you now (every case is "
                                    "finished, disputed, or already claimed by you)", 409)
            c = self._case(camp["id"], best[1])
        spec = c["spec"]
        shots = int(spec["target"]["shard_shots"])
        base = int(camp["manifest"]["seed_base"]) * SEED_STRIDE
        claim_id = "tc_" + secrets.token_hex(8)
        with self.db.tx() as db:
            # take the case's next n: the update locks the row until this commits, so two claims
            # never read the same n (SQLite: BEGIN IMMEDIATE; PostgreSQL: the row lock)
            db.execute("UPDATE campaign_cases SET shards=shards+1 WHERE campaign=? AND case_id=?",
                       (camp["id"], c["case_id"]))
            n = int(db.one("SELECT shards FROM campaign_cases WHERE campaign=? AND case_id=?",
                           (camp["id"], c["case_id"]))["shards"]) - 1
            if n >= SEED_STRIDE:
                raise OfficialError("seeds_exhausted", f"{c['case_id']} has issued all its seeds", 409)
            db.execute("INSERT INTO task_claims(id, campaign, case_id, shard, seed, shots, person, person_name, "
                       "uploader, created_at, expires_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                       (claim_id, camp["id"], c["case_id"], n, base + n, shots, person["id"], person["name"],
                        person.get("uploader"), now, now + CLAIM_TTL_S))
        return {"claim": claim_id, "campaign": camp["id"], "case": c["case_id"], "seed": base + n, "shots": shots,
                "expires": now + CLAIM_TTL_S, "by": person["name"],
                "kit": {**spec["kit"], "download": f"/v1/campaigns/{camp['id']}/kits/{c['case_id']}.zip"},
                "decoder": spec["decoder"], "stim_sha256": spec["stim_sha256"],
                "command": f"python run.py --seed {base + n} --shots {shots} --result result.json"}

    # ------------------------------------------------------------------ results

    def submit_result(self, cid: str, person: dict, result) -> dict:
        """Check one uploaded result against its case and the person's claim, and keep it either way."""
        from .service import OfficialError
        camp = self._campaign(cid)
        if not isinstance(result, dict):
            raise OfficialError("bad_request", "the body must be {\"result\": {...}}", 400)
        now = _now()
        n_day = self.db.one("SELECT COUNT(*) AS n FROM task_results WHERE person=? AND created_at>?",
                            (person["id"], now - 86400))["n"]
        if n_day >= RESULTS_PER_DAY:
            raise OfficialError("rate_limited", f"at most {RESULTS_PER_DAY} results a day per person", 429)
        reasons: list = []
        case_id = result.get("case") if isinstance(result.get("case"), str) else ""
        seed, shots, errors = result.get("seed"), result.get("shots"), result.get("errors")
        spec = None
        if result.get("schema") != RESULT_SCHEMA:
            reasons.append(f"schema must be {RESULT_SCHEMA!r}")
        if result.get("campaign") != camp["id"]:
            reasons.append(f"its campaign is {result.get('campaign')!r}, not {camp['id']!r}")
        row = self.db.one("SELECT spec FROM campaign_cases WHERE campaign=? AND case_id=?", (camp["id"], case_id))
        if row is None:
            reasons.append(f"the campaign has no case {case_id!r}")
        else:
            spec = json.loads(row["spec"])
            if result.get("stim_sha256") != spec["stim_sha256"]:
                reasons.append("its stim_sha256 is not the case's: it sampled another circuit")
        claim = None
        if not _is_int(seed) or not 0 <= seed < 2 ** 63:
            reasons.append("its seed is not a seed this server issues")
        elif spec is not None:
            claim = self.db.one("SELECT * FROM task_claims WHERE campaign=? AND case_id=? AND seed=?",
                                (camp["id"], case_id, seed))
            if claim is None or claim["person"] != person["id"]:
                reasons.append("its seed was not claimed by you for this case")
                claim = None
            elif claim["used_at"] is not None:
                reasons.append("its seed is already used by an accepted result")
                claim = None
        if not _is_int(shots):
            reasons.append("its shots is not an integer")
        elif claim is not None and shots != int(claim["shots"]):
            reasons.append(f"its shots ({shots}) are not the claim's ({claim['shots']})")
        if not _is_int(errors) or not _is_int(shots) or not 0 <= errors <= shots:
            reasons.append("its errors must be an integer between 0 and its shots")
        dec = result.get("decoder")
        dname = dec.get("name") if isinstance(dec, dict) else None
        if spec is not None and dname != spec["decoder"]["name"]:
            reasons.append(f"its decoder is {dname!r}, not the case's {spec['decoder']['name']!r}")
        status = "rejected" if reasons else "accepted"
        rid = "tr_" + secrets.token_hex(8)
        stored = _canon(result)
        if len(stored) > 16384:
            raise OfficialError("too_large", "a result is a few hundred bytes; this one is over 16 KB", 413)
        with self.db.tx() as db:
            if status == "accepted":
                cur = db.execute("UPDATE task_claims SET used_at=? WHERE id=? AND used_at IS NULL", (now, claim["id"]))
                if getattr(cur, "rowcount", 1) == 0:
                    status, reasons = "rejected", ["its seed is already used by an accepted result"]
            db.execute("INSERT INTO task_results(id, campaign, case_id, claim, seed, shots, errors, person, person_name, "
                       "uploader, status, reasons, result, created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (rid, camp["id"], case_id[:200], claim["id"] if claim and status == "accepted" else None,
                        seed if _is_int(seed) and abs(seed) < 2 ** 63 else None,
                        shots if _is_int(shots) and abs(shots) < 2 ** 63 else None,
                        errors if _is_int(errors) and abs(errors) < 2 ** 63 else None,
                        person["id"], person["name"], person.get("uploader"), status, json.dumps(reasons),
                        stored, now))
        rec = self._record(self.db.one("SELECT * FROM task_results WHERE id=?", (rid,)))
        rec["reason"] = "; ".join(rec["reasons"]) if rec["reasons"] else None
        if spec is not None:
            st = pool(spec, self._accepted(camp["id"], case_id).get(case_id, []))
            rec["agreement"] = st["agreement"].get(rid)
            rec["case_status"] = {k: st[k] for k in ("status", "shots", "errors", "rate", "contributors", "progress")}
        return rec
