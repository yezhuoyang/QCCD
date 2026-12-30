"""Goal 3 as shared tasks: campaigns, claims, results and their pooling (docs/goal3-tasks.md).

A CAMPAIGN is one fixed set of cases the operator compiled (`add-campaign <manifest.json>`); its
manifest never changes once loaded.  Each case has one fixed stim circuit and one kit PER GATE
SET (`gate_sets: {"ms": {stim_sha256, kit}, "rzz": {...}}`; a manifest written before gate sets
has only the case's own `stim_sha256` and `kit`, which are its ms circuit).  A person signed in
on qccd.academy CLAIMS a shard of a case in a gate set (one seed, reserved for them for 24
hours), samples it with that gate set's kit on their own computer, decodes it with ANY decoder
they declare, and uploads the RESULT.  The server checks the result against the kit and the
claim and keeps it whether it is accepted or not (the record).

A VARIANT is (gate set, decoder name, decoder version, canonical JSON of the decoder's config),
and for a decoder the project does not ship also the SHA-256 of its source: two different
programs declared under one name and version are two variants, so a variant's reproduction zip
holds exactly one decoder.  Everything is pooled per variant:

    rate        errors / shots, with Wilson's 95% interval (qccd.qec.decode.wilson)
    per round   1 - (1 - rate)^(1/rounds) (qccd.qec.decode.per_round), the interval likewise
    agreement   ONE test a variant (2026-12-17; until then each result's 95% interval against the rest's,
                which disputed a case of 33 agreeing shards by chance alone): Pearson's chi-square
                test of homogeneity over every accepted result, binned so that each bin expects 5
                errors, at a family-wise false-alarm rate of 0.1% -- tested once the results hold
                at least 50 errors or a tenth of the case's max_shots (`homogeneity`).  When it
                rejects, the bins that differ from the rest (Bonferroni) are the results that
                DISAGREE
    status      finished   the target is reached (errors or max_shots), at least
                           min_contributors different people contributed, and none disagrees
                disputed   the test rejects (the operator looks; nothing is deleted)
                unfinished otherwise

The case's REFERENCE variant -- its point on Goal 3 -- is ms with the manifest's decoder: the same
name and canonical config, ANY version (a kit pins its decoder's version, but a participant's
install may differ).  Every variant matching that is marked `reference`; the case's top-level
status and rate are those of the reference variant with the most accepted shots.

A decoder the project does not ship (pymatching, bposd, beam) is uploaded with its source -- a
pip requirement or one Python file -- which the server keeps, deduplicated by SHA-256, and NEVER
runs: it only packs it into the variant's reproduction zip for others to read and run.

A result belongs to its CIRCUIT, not only to the campaign it was submitted to.  A new compile is a
new campaign, and the operator closes the one it replaces, but a case whose circuit in a gate set
is byte-identical in two campaigns (the same `stim_sha256`) is one experiment: each campaign's
status of that case pools the accepted results of every campaign with that circuit, each result
naming the campaign it was submitted to.  Closing or replacing a campaign hides no result that
still holds; a case whose circuit changed starts again, its old results kept with their campaign.

Seeds are `seed_base * 1000000 + n` for the case's n-th shard, one sequence per case across
gate sets: no two shards of a case, in any variant, share a seed.  Campaigns built on one day
share a seed base, so a claim skips every seed already issued for the same circuit in another
campaign, and a result whose seed an accepted result of the same circuit already sampled is
refused: one circuit never pools the same draw twice.

BATCHES (2026-12-05: "there are 231 cases for each gate set; it would be easier to submit all results at
once"): `claim_tasks` claims one shard of every case in a gate set (or of the cases named) and
`submit_results` uploads many results in one request.  Each item is claim_task's or submit_result's own,
with every check of one; a case or result that fails is listed with why and the rest go on.  There is
no limit on claims or results a day (the project lead, 2026-12-12: "There shouldn't be such a limit"),
nor on the claims a person holds open (2026-12-22, after a cap of 500 stopped a contributor halfway
through a campaign of 3,553 cases: "Why there is a limit????").  A batch of results may
carry a decoder file once (`sources`, by SHA-256) for every result that names it.

KINDS (2026-12-05: the noise ladder on every case, "an open task just as the leaderboard"): a manifest's
`kind` is `goal3` (the default: the board's campaign, a compile of every case) or `noise_ladder` (each case
of the campaign named in `of` taken apart by the paper's noise factors, one case a circuit:
qccd/qec/noise_ladder.py).  `GET /v1/campaigns` lists the goal3 campaigns only, as every client before kinds
expects (the newest open one is the board's); `?kind=noise_ladder` or `?kind=all` lists the others.  Claims,
results and pooling are the same for every kind.  `rates` is every case's pooled rate per gate set in a few
numbers, for a page drawing thousands of cases.

REPRODUCTIONS (2026-12-25: "we should reproduce these experiments ... show that we can get similar result
first"; "everyone should see the reproduction result"): a manifest of kind `reproduction` holds published
experiments compiled and sampled here.  It is a kind of its own, so the default list keeps leaving it out and
the board, the Tasks page and `qccd task` keep taking the leaderboard's campaign.  Its `codes` says what each
experiment is and what its paper measured (`_check_reproduction`); a case's `code` is its experiment, and a case
may name its own `noise` model, since an experiment may be sampled under its paper's noise as well as the
study's.  In every other kind a campaign is under one noise model, its `model.noise`.  A paper that measured
several values of one experiment (a rate in each memory basis) gives `published` as a list, each record with a
`label`, and each case of that experiment names in `label` the value it stands beside.

RECORDED ROWS (2026-12-25, the 40-ion stationary chain of arXiv:2606.06455: "rows now, machine page later"): a
reproduction may also hold `recorded`, results that are NOT cases.  A recorded row is one rate with its interval
as one person sampled it on one computer, with what it takes to judge and repeat it: how its circuit was made
(`schedule`: a hand-built one says so), its estimator and decoder in words, its shots, and the files to
download (`files`: the circuits and the script that sampled them).  Nobody claims a recorded row, nothing is
pooled into it and it has no status: the server only keeps it in the manifest and serves it.  It is for an
experiment the claim-and-pool path cannot hold honestly: one whose programme no compiler here wrote and no rule
set checked, or whose estimator is not one circuit's rate.  A reproduction with recorded rows may have no case.

REVISIONS (2026-12-29: "only change Helios's compiler", "we shall still put updated Helios result on the same plot
as other architecture"): a published campaign never changes, so cases of it compiled again are a campaign of
their own, of kind `revision`.  Its `of` names the campaign it revises and `what` says in a sentence or two how
its cases were compiled again.  Each of its cases is a case of that campaign, under the same id and the same
noise model and physics: the same code, point, family, memory and machine (`_check_revision`, at load).  It is a
kind of its own, so the board, the Tasks page and `qccd task` keep taking the leaderboard's campaign; the Goal 3
page draws a revision's case in the place of the case it revises once it has shots, and keeps the revised case
on the page beside it.  Claims, results and pooling are every campaign's.

Who may write: an account key (`Authorization: Bearer`, from signing a workspace in), a browser
grant of purpose "tasks" in the body, or an operator's upload token (credited to its own name).
Reading is open.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
import os
import re
import secrets
import sys
import time
import zipfile
from pathlib import Path

from ..ir.gate_sets import DEFAULT as DEFAULT_GATE_SET
from ..ir.gate_sets import GATE_SETS
from .errors import OfficialError

__all__ = ["CampaignsMixin", "check_manifest", "ManifestError", "CAMPAIGN_SCHEMA", "RESULT_SCHEMA", "KINDS",
           "REPRODUCTION", "REVISION",
           "CLAIM_TTL_S", "SHIPPED_DECODERS",
           "case_gate_sets", "variant_key", "variant_id", "MAX_RESULT_BODY", "MAX_BATCH", "MAX_BATCH_BODY",
           "MAX_CLAIMS_BODY"]

CAMPAIGN_SCHEMA = "qccd.goal3_campaign.v1"
#: a campaign's kinds: the board's compile of every case, that compile taken apart by noise factor,
#: published experiments reproduced (`REPRODUCTION`), and cases of a campaign compiled again (`REVISION`)
KINDS = ("goal3", "noise_ladder", "reproduction", "revision")
#: what may draw a case whose noise model leaks (the kit's circuit.clifft): Clifft, which run.py uses unless
#: told otherwise, and ScaLERQEC's leakage sampler (`run.py --sampler scalerqec`; qccd/qec/reproduce_run.py)
LEAK_SAMPLERS = ("clifft", "scalerqec")

#: the kind whose cases are published experiments, each with the value its paper measured
REPRODUCTION = "reproduction"
#: the kind whose cases are cases of the campaign named in `of`, compiled again (REVISIONS)
REVISION = "revision"
#: a paper as a record of a measured value names it: an arXiv identifier, or a DOI
_SOURCE = re.compile(r"(arXiv:\d{4}\.\d{4,5}(v\d+)?|doi:10\.\d{4,9}/[^\s]{1,120})")
RESULT_SCHEMA = "qccd.goal3_result.v1"
#: the decoders run.py ships: a result naming one needs no source
SHIPPED_DECODERS = ("pymatching", "bposd", "beam")
#: a claim reserves its seed for its person for this long
CLAIM_TTL_S = 24 * 3600
#: at most this many cases or results in one batch request
MAX_BATCH = 500
#: when a variant's results are enough to judge whether they agree
AGREE_MIN_ERRORS = 50
#: the family-wise false-alarm rate of a case's homogeneity test (`homogeneity`): a case of agreeing
#: results is disputed by chance once in a thousand (the project lead, 2026-12-17)
DISPUTE_ALPHA = 1e-3
#: a bin of results expects at least this many errors, and as many successes, at the pooled rate
BIN_MIN_EXPECTED = 5
#: campaigns whose cases (or rates) are kept as the JSON sent, the last ones read
MAX_KEPT = 4
AGREE_MIN_SHOTS_FRACTION = 10
SEED_STRIDE = 1_000_000
#: a custom decoder's file, and the upload that carries it (JSON escaping can double a text)
MAX_SOURCE = 1_000_000
MAX_RESULT_BODY = 3 * MAX_SOURCE
#: a batch of claims (case ids), and a batch of results (each at most 16 KB without its decoder file) with
#: its decoder files, each carried once
MAX_CLAIMS_BODY = 128 * 1024
MAX_BATCH_BODY = MAX_BATCH * 16384 + 3 * MAX_SOURCE
#: names a decoder file may not take: the kit's own scripts
RESERVED_FILES = ("run.py", "regenerate.py")

_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@+-]{0,63}")
_HEX64 = re.compile(r"[0-9a-f]{64}")
_PYFILE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,63}\.py")
_ENTRY = re.compile(r"[A-Za-z_][A-Za-z0-9_.]{0,127}:[A-Za-z_][A-Za-z0-9_]{0,63}")
#: one requirement: a name, extras, version clauses -- no option (`--index-url`), no URL, one line
_REQUIREMENT = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}(\[[A-Za-z0-9._,-]{1,100}\])?"
                          r"( ?(==|>=|<=|~=|!=|>|<|===) ?[A-Za-z0-9.*+!_-]{1,40})?"
                          r"(, ?(==|>=|<=|~=|!=|>|<) ?[A-Za-z0-9.*+!_-]{1,40}){0,3}")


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


def _text(v, n: int) -> bool:
    return isinstance(v, str) and 0 < len(v.strip()) and len(v) <= n


def case_gate_sets(spec: dict) -> dict:
    """A case's circuit and kit per gate set; a manifest from before gate sets has the ms one only."""
    gs = spec.get("gate_sets")
    if isinstance(gs, dict) and gs:
        return gs
    return {DEFAULT_GATE_SET: {"stim_sha256": spec["stim_sha256"], "kit": spec["kit"]}}


def variant_key(gate_set: str, name: str, version: str, config: dict, source_sha256: str | None = None) -> list:
    """(gate set, decoder name, version, canonical config) -- and, for a decoder the project does
    not ship, its source's SHA-256."""
    key = [gate_set, name, version, _canon(config or {})]
    if name not in SHIPPED_DECODERS:
        key.append(source_sha256 or "")
    return key


def variant_id(key: list) -> str:
    """The variant's short stable id: the first 12 hex digits of the SHA-256 of its canonical key."""
    return _sha(key)[:12]


def _check_kit(kit, where: str, need) -> None:
    need(isinstance(kit, dict), f"{where}: kit must be {{url, sha256, bytes}}")
    url = kit.get("url")
    need(isinstance(url, str) and url and not url.startswith("/") and "://" not in url and "\\" not in url
         and ".." not in url.split("/") and url.endswith(".zip"),
         f"{where}: kit.url must be a relative path to a .zip (relative to /board/goal3/)")
    need(isinstance(kit.get("sha256"), str) and _HEX64.fullmatch(kit["sha256"]),
         f"{where}: kit.sha256 must be 64 lowercase hex digits")
    need(_is_int(kit.get("bytes")) and kit["bytes"] >= 0, f"{where}: kit.bytes must be a byte count")


def _check_published(pub, where: str, need) -> None:
    """The value a paper measured, as a reproduction stands beside it: `value` is a logical error rate per round
    and per logical qubit, the page's own metric, with `lo` and `hi` its interval where the paper gives one;
    `source` names the paper and `what` says what was measured.  Where the paper's own number is another metric,
    `reported` is that number as printed and `conversion` says how `value` follows from it."""
    need(isinstance(pub, dict), f"{where}: published must be {{value, source, what, lo?, hi?, reported?, conversion?}}, "
                                "or a list of such records, each with a label")
    v = pub.get("value")
    need(_is_num(v) and 0 < v < 1, f"{where}: published.value must be a rate between 0 and 1, per round and per "
                                   "logical qubit")
    for k in ("lo", "hi"):
        need(pub.get(k) is None or (_is_num(pub[k]) and 0 <= pub[k] <= 1), f"{where}: published.{k} must be a rate")
    need((pub.get("lo") is None) == (pub.get("hi") is None), f"{where}: published.lo and published.hi come together")
    need(pub.get("lo") is None or pub["lo"] <= v <= pub["hi"], f"{where}: published.value must lie in [lo, hi]")
    need(isinstance(pub.get("source"), str) and _SOURCE.fullmatch(pub["source"]),
         f"{where}: published.source must name the paper (arXiv:2511.05465, or doi:10.1234/...)")
    need(_text(pub.get("what"), 300), f"{where}: published.what must say what the paper measured")
    need(pub.get("reported") is None or _text(pub["reported"], 200),
         f"{where}: published.reported, when given, is the paper's own number as printed")
    need(pub.get("conversion") is None or _text(pub["conversion"], 600),
         f"{where}: published.conversion, when given, says how value follows from the paper's own number")
    need((pub.get("reported") is None) == (pub.get("conversion") is None),
         f"{where}: published.reported and published.conversion come together (a number in another metric, and "
         "how it became a rate per round and per logical qubit)")


def _check_recorded(m: dict, need) -> None:
    """A reproduction's `recorded` rows (RECORDED ROWS above): each one rate per round and per logical qubit, as
    one person sampled it, with its interval, its noise model, how it was made and the files that repeat it."""
    rows = m.get("recorded")
    if rows is None:
        return
    need(m.get("kind") == REPRODUCTION, "only a reproduction campaign holds recorded rows")
    need(isinstance(rows, list) and rows, "recorded, when given, is a non-empty list of rows")
    seen = set()
    for i, r in enumerate(rows):
        where = f"recorded[{i}]"
        need(isinstance(r, dict), f"{where} must be an object")
        for k in ("code", "point", "noise"):
            need(isinstance(r.get(k), str) and _NAME.fullmatch(r[k]), f"{where}: {k} must be a short name")
        where = f"recorded {r['code']}/{r['point']}" + (f" ({r['label']})" if isinstance(r.get("label"), str) else "")
        need(_text(r.get("family"), 40), f"{where}: family must name its machine family")
        need(r.get("label") is None or _text(r["label"], 40), f"{where}: label, when given, is text")
        key = (r["code"], r["point"], r.get("label"), r["noise"])
        need(key not in seen, f"{where}: appears twice under {r['noise']}")
        seen.add(key)
        v = r.get("value")
        need(_is_num(v) and 0 < v < 1, f"{where}: value must be a rate between 0 and 1, per round and per logical qubit")
        for k in ("lo", "hi"):
            need(_is_num(r.get(k)) and 0 <= r[k] <= 1, f"{where}: {k} must be a rate (the 95% interval)")
        need(r["lo"] <= v <= r["hi"], f"{where}: value must lie in [lo, hi]")
        need(_is_int(r.get("ions")) and r["ions"] >= 1, f"{where}: ions must be a positive integer")
        need(r.get("T_round_ms") is None or (_is_num(r["T_round_ms"]) and r["T_round_ms"] > 0),
             f"{where}: T_round_ms, when given, must be a positive number")
        # a row whose physical two-qubit gate is not its noise model's own (one model, a gate error a code)
        need(r.get("two_qubit_error") is None or (_is_num(r["two_qubit_error"]) and 0 < r["two_qubit_error"] < 1),
             f"{where}: two_qubit_error, when given, must be a rate between 0 and 1")
        need(_text(r.get("schedule"), 60), f"{where}: schedule must say in a few words how its circuit was made "
                                           "(hand-built schedule; compiled and rule-checked)")
        need(r.get("schedule_about") is None or _text(r["schedule_about"], 400),
             f"{where}: schedule_about, when given, says it in a sentence")
        need(_text(r.get("estimator"), 600), f"{where}: estimator must say how the rate follows from the shots")
        need(_text(r.get("decoder"), 300), f"{where}: decoder must say what decoded the shots")
        for k in ("shots", "circuits", "computers"):
            need(_is_int(r.get(k)) and r[k] >= 1, f"{where}: {k} must be a positive integer (shots a circuit, the "
                                                  "circuits the estimator takes, the computers that sampled them)")
        need(isinstance(r.get("when"), str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["when"]),
             f"{where}: when must be the day it was sampled (2026-12-25)")
        for k in ("rejected", "rejected_measured"):
            need(r.get(k) is None or (_is_num(r[k]) and 0 <= r[k] < 1),
                 f"{where}: {k}, when given, is the share of shots rejected")
        notes = r.get("notes", [])
        need(isinstance(notes, list) and len(notes) <= 8 and all(_text(x, 400) for x in notes),
             f"{where}: notes, when given, is a list of at most 8 short texts")
        files = r.get("files")
        need(isinstance(files, list) and files, f"{where}: files must list what to download to repeat it")
        for j, f in enumerate(files):
            _check_kit(f, f"{where}, files[{j}]", need)
            need(_text(f.get("what"), 300), f"{where}, files[{j}]: what must say what the file holds")


def _check_reproduction(m: dict, need) -> None:
    """A `reproduction` campaign's `codes`: each reproduced experiment's name, its logical qubits (the page
    compares a rate per logical qubit), and the value its paper measured."""
    notes = m.get("notes", [])
    need(isinstance(notes, list) and len(notes) <= 12 and all(_text(x, 700) for x in notes),
         "notes, when given, is a list of at most 12 short texts: what a reader must know of the whole reproduction")
    codes = m.get("codes")
    need(isinstance(codes, dict) and codes,
         "a reproduction campaign says what it reproduces in `codes`: {<code>: {title, short, logical_qubits, "
         "published}}")
    for code, d in codes.items():
        where = f"codes.{code}"
        need(isinstance(code, str) and _NAME.fullmatch(code) and isinstance(d, dict),
             f"{where}: a code is a short name and its entry an object")
        need(_text(d.get("title"), 200) and _text(d.get("short"), 40),
             f"{where}: title and short must be non-empty strings (short is the chart's label)")
        need(d.get("about") is None or _text(d["about"], 2000), f"{where}: about, when given, must be text")
        need(_is_int(d.get("logical_qubits")) and d["logical_qubits"] >= 1,
             f"{where}: logical_qubits must be a positive integer")
        need(d.get("noise") is None or (isinstance(d["noise"], str) and _NAME.fullmatch(d["noise"])),
             f"{where}: noise, when given, names a noise model")
        pub = d.get("published")
        mine = [c for c in (m.get("cases") or []) + (m.get("recorded") or [])
                if isinstance(c, dict) and c.get("code") == code]
        if isinstance(pub, list):
            # several measured values of one experiment (one a memory basis): each named, each case beside one
            need(len(pub) >= 2, f"{where}: a list of published values holds at least two; give one as an object")
            for j, one in enumerate(pub):
                _check_published(one, f"{where}, published[{j}]", need)
                need(_text(one.get("label"), 40), f"{where}, published[{j}]: label must say which value it is "
                                                  "(X memory, Z memory)")
            labels = [one["label"] for one in pub]
            need(len(set(labels)) == len(labels), f"{where}: two published values share a label")
            for c in mine:
                need(c.get("label") in labels, f"{c.get('id') or 'recorded ' + str(c.get('code'))}: label must be "
                                               f"one of {labels}, the published value it stands beside")
        else:
            _check_published(pub, where, need)
            need(pub.get("label") is None or _text(pub["label"], 40), f"{where}: published.label, when given, is text")
            for c in mine:
                need(c.get("label") in (None, pub.get("label")),
                     f"{c.get('id') or 'recorded ' + str(c.get('code'))}: label must be its experiment's "
                     "published.label")
    used = {c.get("code") for c in (m.get("cases") or []) + (m.get("recorded") or []) if isinstance(c, dict)}
    need(used == set(codes), "codes must describe exactly the codes of the cases and the recorded rows: "
                             f"{sorted(used ^ set(codes), key=str)} differ")


def check_manifest(m) -> dict:
    """A campaign manifest (`qccd.goal3_campaign.v1`) as the contract states it, or ManifestError
    naming the first thing wrong."""
    def need(ok, msg):
        if not ok:
            raise ManifestError(msg)
    need(isinstance(m, dict), "the manifest must be a JSON object")
    need(m.get("schema") == CAMPAIGN_SCHEMA, f"schema must be {CAMPAIGN_SCHEMA!r}")
    need(isinstance(m.get("id"), str) and _NAME.fullmatch(m["id"]),
         "id must be a short name of letters, digits and _ . @ + - (e.g. goal3-paper@1)")
    for k in ("title", "created"):
        need(isinstance(m.get(k), str) and m[k].strip(), f"{k} must be a non-empty string")
    for k in ("source", "model"):
        need(isinstance(m.get(k), dict), f"{k} must be an object")
    kind = m.get("kind", "goal3")
    need(kind in KINDS, f"kind must be one of {list(KINDS)}")
    if kind == "noise_ladder":
        need(isinstance(m.get("of"), str) and _NAME.fullmatch(m["of"]),
             "a noise_ladder campaign names in `of` the campaign whose cases it takes apart")
    if kind == REVISION:
        need(isinstance(m.get("of"), str) and _NAME.fullmatch(m["of"]) and m["of"] != m.get("id"),
             "a revision names in `of` the campaign whose cases it compiles again")
        need(_text(m.get("what"), 600), "a revision says in `what` how its cases were compiled again, in a "
                                        "sentence or two (600 characters at most)")
    sb = m.get("seed_base")
    need(_is_int(sb) and sb > 0 and sb * SEED_STRIDE + SEED_STRIDE - 1 < 2 ** 63,
         "seed_base must be a positive integer small enough that seed_base * 1000000 + n fits 63 bits")
    cases = m.get("cases")
    # a reproduction may hold recorded rows and no case (RECORDED ROWS)
    need(isinstance(cases, list) and (cases or (kind == REPRODUCTION and m.get("recorded"))),
         "cases must be a non-empty list (a reproduction with recorded rows may have none)")
    _check_recorded(m, need)
    seen, kit_urls = set(), {}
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
        # one campaign, one noise model, but a reproduction's: an experiment there may be sampled under its
        # paper's noise as well as the study's
        need(c.get("noise") is None or (isinstance(c["noise"], str) and _NAME.fullmatch(c["noise"])
                                        and (kind == REPRODUCTION or c["noise"] == m["model"].get("noise"))),
             f"{where}: noise must be the campaign's model.noise (only a reproduction's case names its own)")
        need(isinstance(c.get("rules_failed"), list), f"{where}: rules_failed must be a list")
        need(not c["rules_failed"], f"{where}: its program breaks {c['rules_failed']}: a case is published only "
                                    "when its program holds every rule of its family's set")
        d = c.get("decoder")
        need(isinstance(d, dict) and isinstance(d.get("name"), str) and d["name"]
             and isinstance(d.get("config", {}), dict), f"{where}: decoder must be {{name, label, config}}")
        gsets = c.get("gate_sets")
        if gsets is None:
            need(isinstance(c.get("stim_sha256"), str) and _HEX64.fullmatch(c["stim_sha256"]),
                 f"{where}: stim_sha256 must be 64 lowercase hex digits (or give gate_sets)")
            _check_kit(c.get("kit"), where, need)
        else:
            need(isinstance(gsets, dict) and gsets, f"{where}: gate_sets must be {{ms: {{stim_sha256, kit}}, ...}}")
            unknown = sorted(set(gsets) - set(GATE_SETS))
            need(not unknown, f"{where}: gate_sets names {unknown}; the gate sets are {list(GATE_SETS)}")
            need(DEFAULT_GATE_SET in gsets, f"{where}: gate_sets must have {DEFAULT_GATE_SET}, the reference "
                                            "variant's gate set (the case's point on Goal 3)")
            for gs, v in gsets.items():
                w = f"{where}, gate set {gs}"
                need(isinstance(v, dict) and isinstance(v.get("stim_sha256"), str)
                     and _HEX64.fullmatch(v["stim_sha256"]), f"{w}: stim_sha256 must be 64 lowercase hex digits")
                # a noise model that leaks: the circuit Clifft samples (circuit.clifft); circuit.stim is then
                # only the decoder's prior
                need(v.get("clifft_sha256") is None or (isinstance(v["clifft_sha256"], str)
                                                        and _HEX64.fullmatch(v["clifft_sha256"])),
                     f"{w}: clifft_sha256, when given, must be 64 lowercase hex digits")
                _check_kit(v.get("kit"), w, need)
            ms = gsets[DEFAULT_GATE_SET]
            need(c.get("stim_sha256") in (None, ms["stim_sha256"]) and c.get("kit") in (None, ms["kit"]),
                 f"{where}: its own stim_sha256 and kit, when given, must be gate_sets.{DEFAULT_GATE_SET}'s")
        refused = c.get("gate_sets_refused", {})
        need(isinstance(refused, dict) and all(k in GATE_SETS and _text(v, 2000) for k, v in refused.items()),
             f"{where}: gate_sets_refused must map a gate set to why the family cannot compile to it")
        both = sorted(set(refused) & set(case_gate_sets(c)))
        need(not both, f"{where}: {both} is both offered and refused")
        for gs, v in case_gate_sets(c).items():
            u = v["kit"]["url"]
            need(u not in kit_urls, f"{where}, gate set {gs}: kit.url {u} is also {kit_urls.get(u)}'s")
            kit_urls[u] = f"{c['id']} {gs}"
        lad = c.get("ladder")
        need(lad is None or (isinstance(lad, dict) and isinstance(lad.get("steps"), list) and lad["steps"]
                             and all(isinstance(x, str) and 0 < len(x) <= 64 for x in lad["steps"])),
             f"{where}: ladder must be {{steps: [step, ...], ...}}: the noise ladder's steps this circuit stands for")
        t = c.get("target")
        need(isinstance(t, dict), f"{where}: target must be {{errors, max_shots, shard_shots, min_contributors}}")
        for k in ("errors", "max_shots", "shard_shots"):
            need(_is_int(t.get(k)) and t[k] >= 1, f"{where}: target.{k} must be a positive integer")
        need(t["shard_shots"] <= t["max_shots"], f"{where}: target.shard_shots exceeds target.max_shots")
        need(_is_int(t.get("min_contributors")) and t["min_contributors"] >= 2,
             f"{where}: target.min_contributors must be at least 2 (a case is published only when two "
             "different people's results agree)")
    if kind == REPRODUCTION:
        _check_reproduction(m, need)
    return m


def _interval(errors: int, shots: int, rounds: int) -> dict:
    from ..qec.decode import per_round, wilson
    rate = errors / shots if shots else None
    lo, hi = wilson(errors, shots)
    return {"per_shot": rate, "lo": lo, "hi": hi,
            "per_round": per_round(rate, rounds) if rate is not None else None,
            "per_round_lo": per_round(lo, rounds), "per_round_hi": per_round(hi, rounds)}


def _gammq(a: float, x: float) -> float:
    """The regularized upper incomplete gamma function Q(a, x) (Numerical Recipes 6.2: the series below
    a + 1, the continued fraction above)."""
    if x <= 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, s = a, 1.0 / a
        d = s
        for _ in range(10_000):
            ap += 1
            d *= x / ap
            s += d
            if abs(d) < abs(s) * 1e-15:
                break
        return max(0.0, 1.0 - s * math.exp(-x + a * math.log(x) - gln))
    tiny = 1e-300
    b = x + 1 - a
    c, d = 1 / tiny, 1 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2
        d = an * d + b
        d = tiny if abs(d) < tiny else d
        c = b + an / c
        c = tiny if abs(c) < tiny else c
        d = 1 / d
        h *= d * c
        if abs(d * c - 1) < 1e-15:
            break
    return min(1.0, math.exp(-x + a * math.log(x) - gln) * h)


def chi2_sf(x: float, df: int) -> float:
    """P(X >= x) for X chi-square with `df` degrees of freedom."""
    return _gammq(df / 2.0, x / 2.0) if df > 0 else 1.0


def _two_sided(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2.0))


def homogeneity(results: list) -> dict | None:
    """ONE test of whether a variant's accepted results share one error rate (the project lead, 2026-12-17:
    the disputes of goal3-paper@10 were one contributor's 33 shards of a case each tested against the rest at
    95%, so a case was disputed by chance alone).  Pearson's chi-square test of homogeneity over BINS of
    results: each person's results, in the order they came, are binned until a bin expects at least
    BIN_MIN_EXPECTED errors and failures at the pooled rate (Cochran's rule; a person's remainder joins
    their last bin, and a person whose whole share expects fewer is one bin), so that a shard of a few
    errors cannot carry the statistic.  The bins depend on the shots and the pooled rate, never on which
    shard holds the errors.  The case is disputed when p < DISPUTE_ALPHA, a family-wise rate over all its
    results.  Then a bin disagrees when its own two-proportion test against the rest has p below
    DISPUTE_ALPHA / bins (Bonferroni), or, if none does, the bin farthest from the rest.  None when there
    are fewer than two bins or no error at all."""
    shots = sum(r["shots"] for r in results)
    errors = sum(r["errors"] for r in results)
    if not shots or errors == 0 or errors == shots:
        return None
    rate = errors / shots
    need = BIN_MIN_EXPECTED / min(rate, 1 - rate)     # shots for a bin to expect enough of both outcomes
    bins: list = []
    order: list = []
    by: dict = {}
    for r in results:
        if r["person"] not in by:
            order.append(r["person"])
        by.setdefault(r["person"], []).append(r)
    for p in order:
        mine: list = []
        cur: list = []
        for r in by[p]:
            cur.append(r)
            if sum(x["shots"] for x in cur) >= need:
                mine.append(cur)
                cur = []
        if cur:
            if mine:
                mine[-1] += cur
            else:
                mine.append(cur)
        bins += mine
    if len(bins) < 2:
        return None
    stat = 0.0
    sizes = []
    for b in bins:
        n, e = sum(r["shots"] for r in b), sum(r["errors"] for r in b)
        sizes.append((n, e))
        stat += (e - n * rate) ** 2 / (n * rate * (1 - rate))
    df = len(bins) - 1
    p = chi2_sf(stat, df)
    out = {"test": "chi-square homogeneity over bins of results", "bins": len(bins), "chi2": round(stat, 6),
           "df": df, "p": p, "alpha": DISPUTE_ALPHA, "disputed": p < DISPUTE_ALPHA, "disagreeing": []}
    if out["disputed"]:
        zs = []
        for b, (n, e) in zip(bins, sizes):
            n_o, e_o = shots - n, errors - e
            pp = (e + e_o) / (n + n_o)
            se = math.sqrt(pp * (1 - pp) * (1 / n + 1 / n_o))
            zs.append(((e / n - e_o / n_o) / se) if se > 0 else 0.0)
        flagged = [i for i, z in enumerate(zs) if _two_sided(z) < DISPUTE_ALPHA / len(bins)]
        if not flagged:
            flagged = [max(range(len(bins)), key=lambda i: abs(zs[i]))]
        out["disagreeing"] = [r["id"] for i in flagged for r in bins[i]]
    return out


def _wire(x) -> bytes:
    """JSON as the service sends it."""
    return json.dumps(x, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def _joined(parts: list):
    """The parts with a comma before each but the first."""
    for i, p in enumerate(parts):
        yield b"," + p if i else p


def pool(case: dict, results: list) -> dict:
    """A variant's status from its ACCEPTED results (each {id, person, by, shots, errors}): the
    pooled rates with their intervals, the contributors, each result's agreement with the rest
    (`homogeneity`: one test over all of them), and finished / disputed / unfinished."""
    t, rounds = case["target"], int(case["rounds"])
    shots = sum(r["shots"] for r in results)
    errors = sum(r["errors"] for r in results)
    agreement, disagree = {}, []
    # tested once the results hold enough to judge (AGREE_MIN_ERRORS errors, or a tenth of max_shots)
    enough = errors >= AGREE_MIN_ERRORS or shots * AGREE_MIN_SHOTS_FRACTION >= t["max_shots"]
    test = homogeneity(results) if enough and len(results) > 1 else None
    if test is None:
        agreement = {r["id"]: "untested" for r in results}
    else:
        disagree = list(test["disagreeing"])
        agreement = {r["id"]: ("disagrees" if r["id"] in disagree else "agrees") for r in results}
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
            **({"homogeneity": {k: v for k, v in test.items() if k != "disagreeing"}} if test else {}),
            "progress": {"errors": errors / t["errors"], "shots": shots / t["max_shots"],
                         "contributors": len(people), "target_reached": reached}}


def _source_summary(src: dict | None) -> dict | None:
    """What a record says of a decoder's source: never its text, and where to fetch it."""
    if not isinstance(src, dict):
        return None
    out = {k: src.get(k) for k in ("kind", "filename", "requirement", "entry", "sha256") if src.get(k) is not None}
    for k, v in list(out.items()):
        out[k] = str(v)[:200]
    if src.get("stored") and out.get("sha256"):
        out["url"] = f"/v1/decoder-sources/{out['sha256']}"
    return out


def _check_decoder(dec, reasons: list) -> dict | None:
    """The declared decoder of a result, checked: {name, version, config, description, url, source}
    with the source's text and SHA-256 when it carries one; None (and why, in `reasons`) if not."""
    if not isinstance(dec, dict):
        reasons.append("it declares no decoder: {name, version, config} (and description, url and source "
                       "for a decoder the project does not ship)")
        return None
    bad = len(reasons)
    name, version, config = dec.get("name"), dec.get("version"), dec.get("config", {})
    if not _text(name, 80) or not _NAME.fullmatch(name):
        reasons.append("its decoder's name must be a short name (letters, digits, _ . @ + -)")
    if not _text(version, 80):
        reasons.append("its decoder's version is missing (the version of the decoder package or program)")
    if not isinstance(config, dict) or len(_canon(config)) > 4096:
        reasons.append("its decoder's config must be a JSON object (its settings) of at most 4 KB")
    out = {"name": name, "version": version, "config": config if isinstance(config, dict) else {}}
    src = dec.get("source")
    if isinstance(name, str) and name in SHIPPED_DECODERS:
        if src is not None:
            reasons.append(f"{name} is a decoder run.py ships and takes no source: a decoder of your own needs a "
                           "name of its own")
        return out if len(reasons) == bad else None
    # a decoder the project does not ship: what it is, where it comes from, and its code
    if not _text(dec.get("description"), 1000):
        reasons.append("a decoder the project does not ship needs a description (what it is, in a sentence or two)")
    url = dec.get("url")
    if not (isinstance(url, str) and re.fullmatch(r"https?://[^\s<>\"]{1,490}", url)):
        reasons.append("a decoder the project does not ship needs a url (its code or paper, http(s)://...)")
    out.update(description=dec.get("description"), url=url)
    if not isinstance(src, dict):
        reasons.append("a decoder the project does not ship must carry its source: {kind: pip, requirement, entry} "
                       "or {kind: file, filename, entry, sha256, text}")
        return None
    kind = src.get("kind")
    if kind == "pip":
        req, entry = src.get("requirement"), src.get("entry")
        if not (isinstance(req, str) and _REQUIREMENT.fullmatch(req)):
            reasons.append("its source's requirement must be one pip requirement (a name, extras, versions; no "
                           "option, URL or second line), e.g. somedecoder==1.2.3")
        if not (isinstance(entry, str) and _ENTRY.fullmatch(entry)):
            reasons.append("its source's entry must be module:factory, e.g. somedecoder.qccd:make")
        if len(reasons) == bad:
            s = {"kind": "pip", "requirement": req, "entry": entry}
            out["source"] = {**s, "sha256": _sha(s)}
    elif kind == "file":
        fn, entry, sha, text = src.get("filename"), src.get("entry"), src.get("sha256"), src.get("text")
        if not (isinstance(fn, str) and _PYFILE.fullmatch(fn)) or fn in RESERVED_FILES:
            reasons.append("its source's filename must be one Python file name (my_decoder.py), not one of the "
                           f"kit's own {list(RESERVED_FILES)}")
        elif not (isinstance(entry, str) and entry == f"{fn[:-3]}:{entry.partition(':')[2]}"
                  and _ENTRY.fullmatch(entry)):
            reasons.append(f"its source's entry must be {fn[:-3]}:<factory>, a factory in that file")
        if not isinstance(text, str) or not text:
            reasons.append("its source's text (the file) is missing")
        else:
            raw = text.encode("utf-8")
            if len(raw) > MAX_SOURCE:
                reasons.append("its source's file is larger than 1 MB")
            elif sha != hashlib.sha256(raw).hexdigest():
                reasons.append("its source's sha256 is not the SHA-256 of its text (UTF-8)")
        if len(reasons) == bad:
            out["source"] = {"kind": "file", "filename": fn, "entry": entry, "sha256": sha, "text": text}
    else:
        reasons.append("its source's kind must be pip or file")
    return out if len(reasons) == bad else None


class CampaignsMixin:
    """`OfficialService` methods for Goal 3's campaigns (tables `campaigns`, `campaign_cases`,
    `task_claims`, `task_results`, `decoder_sources` in db.py)."""

    kits_dir: Path

    # ------------------------------------------------------------------ the operator

    def add_campaign(self, manifest: dict) -> dict:
        """Load a campaign.  The same manifest again changes nothing; a different one under an
        existing id is refused (a new compile is a new campaign)."""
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
        if m.get("kind") == REVISION:
            self._check_revision(m)
        with self.db.tx() as db:
            db.execute("INSERT INTO campaigns(id, title, manifest, manifest_sha256, created_at) VALUES(?,?,?,?,?)",
                       (m["id"], m["title"], _canon(m), digest, _now()))
            for i, c in enumerate(m["cases"]):
                db.execute("INSERT INTO campaign_cases(campaign, case_id, position, spec, spec_sha256, shards) "
                           "VALUES(?,?,?,?,?,0)", (m["id"], c["id"], i, _canon(c), _sha(c)))
        return {"campaign": m["id"], "cases": len(m["cases"]), "added": True, "manifest_sha256": digest}

    def _check_revision(self, m: dict) -> None:
        """A revision stands on a loaded campaign (REVISIONS): its `of` is one, under the same noise model and
        physics, and each of its cases is a case of that campaign (the same code, point, family, memory and
        machine) compiled again.  Anything else is refused: a page draws a revision's case in the place of the
        case with its id, which only these make the same question."""
        of = self.db.one("SELECT manifest FROM campaigns WHERE id=?", (m["of"],))
        if of is None:
            raise OfficialError("bad_manifest", f"a revision's `of` must be a loaded campaign; {m['of']} is not", 422)
        base = json.loads(of["manifest"])
        if base.get("kind", "goal3") != "goal3":
            raise OfficialError("bad_manifest", f"a revision compiles a board's campaign again; {m['of']} is a "
                                f"{base.get('kind')} campaign", 422)
        for k in ("noise", "physics"):
            if (base.get("model") or {}).get(k) != m["model"].get(k):
                raise OfficialError("bad_manifest", f"a revision is under its campaign's model: {m['of']} has {k} "
                                    f"{(base.get('model') or {}).get(k)}, this manifest {m['model'].get(k)}", 422)
        was = {c["id"]: c for c in base["cases"]}
        for c in m["cases"]:
            b = was.get(c["id"])
            if b is None:
                raise OfficialError("bad_manifest", f"case {c['id']} is no case of {m['of']}: a revision compiles "
                                    "that campaign's own cases again", 422)
            for k in ("family", "rounds", "ions"):
                if b.get(k) != c.get(k):
                    raise OfficialError("bad_manifest", f"case {c['id']}: its {k} is {c.get(k)}, {m['of']}'s is "
                                        f"{b.get(k)}: a revision changes how a case is compiled, not what it is", 422)

    def close_campaign(self, cid: str, reason: str) -> dict:
        """Close a campaign to new claims, for a reason everyone reads (its model replaced, say).
        Nothing is deleted: its cases, claims and results stay on the record and readable, and a
        result for a seed already claimed is still taken.  Closing again changes nothing."""
        camp = self._campaign(cid)
        reason = str(reason or "").strip()
        if not reason or len(reason) > 1000:
            raise OfficialError("bad_request", "a closed campaign says why, in at most 1000 characters", 400)
        if camp.get("closed_at") is not None:
            return {"campaign": camp["id"], "closed": True, "closed_at": camp["closed_at"],
                    "reason": camp.get("closed_reason"), "changed": False}
        now = _now()
        self.db.execute("UPDATE campaigns SET closed_at=?, closed_reason=? WHERE id=?", (now, reason, camp["id"]))
        return {"campaign": camp["id"], "closed": True, "closed_at": now, "reason": reason, "changed": True}

    @staticmethod
    def _closed(row: dict) -> dict:
        return {"closed": row.get("closed_at") is not None, "closed_at": row.get("closed_at"),
                "closed_reason": row.get("closed_reason")}

    def missing_kits(self, cid: str) -> list:
        """`<case> <gate set>` of every kit the kits directory does not hold yet."""
        camp = self._campaign(cid)
        return [f"{c['id']} {gs}" for c, _ in self._specs(camp["id"]) for gs, v in case_gate_sets(c).items()
                if not self._kit_file(camp["id"], v["kit"]).is_file()]

    # ------------------------------------------------------------------ reading (open)

    # What is held in memory (2026-12-22: the api was killed at its limit again and again, once a campaign held
    # 3,553 cases and 60,000 results).  A request reads what it is about: a campaign's row without its manifest
    # (megabytes, and most requests want one case of it), one case's results at a time.  What every reader asks
    # for again and again -- each case's status -- is kept as the bytes it is sent as, until the case changes.

    def _campaign(self, cid: str) -> dict:
        """A campaign's row, without its manifest (`_manifest_text`, `_facts`)."""
        row = self.db.one("SELECT id, title, manifest_sha256, created_at, closed_at, closed_reason FROM campaigns "
                          "WHERE id=?", (str(cid),))
        if row is None:
            raise OfficialError("unknown_campaign", f"no campaign {cid!r}", 404)
        return row

    def _manifest_text(self, cid: str) -> str:
        return self.db.one("SELECT manifest FROM campaigns WHERE id=?", (cid,))["manifest"]

    def _specs(self, cid: str):
        """(spec, shards issued) of each case of a campaign in its order, one at a time."""
        for r in self.db.rows("SELECT spec, shards FROM campaign_cases WHERE campaign=? ORDER BY position", (cid,)):
            yield json.loads(r["spec"]), int(r["shards"])

    def _case(self, cid: str, case_id: str) -> dict:
        row = self.db.one("SELECT * FROM campaign_cases WHERE campaign=? AND case_id=?", (str(cid), str(case_id)))
        if row is None:
            raise OfficialError("unknown_case", f"the campaign {cid} has no case {case_id!r}", 404)
        return {**row, "spec": json.loads(row["spec"])}

    def _circuits(self) -> dict:
        """(campaign, case) -> {gate set: a number, the same for the same (stim_sha256, clifft_sha256 or
        None)} for every loaded campaign: a circuit is what was SAMPLED, so a leaking case (sampled by Clifft from circuit.clifft) is never
        the circuit of a case sampled by stim, even where its folded circuit.stim is the same bytes.  A
        manifest never changes once loaded (add_campaign writes a campaign and its cases in one
        transaction), so this is read again only when the set of campaigns changes."""
        ids = tuple(sorted(r["id"] for r in self.db.all("SELECT id FROM campaigns")))
        cached = self.__dict__.get("_circuit_cache")
        if cached is None or cached[0] != ids:
            m: dict = {}
            number: dict = {}       # a circuit's hashes -> its number: only whether two are the same is ever asked
            for r in self.db.rows("SELECT campaign, case_id, spec FROM campaign_cases"):
                m[(sys.intern(r["campaign"]), sys.intern(r["case_id"]))] = {
                    sys.intern(g): number.setdefault((v["stim_sha256"], v.get("clifft_sha256")), len(number))
                    for g, v in case_gate_sets(json.loads(r["spec"])).items()}
            cached = (ids, m)
            self.__dict__["_circuit_cache"] = cached
        return cached[1]

    def _sharing(self, cid: str, case_id: str, gate_set: str) -> list:
        """The campaigns whose case `case_id` has cid's circuit in `gate_set`: cid first, then the
        others, newest first.  Empty when cid's case has no such circuit."""
        circ = self._circuits()
        want = circ.get((cid, case_id), {}).get(gate_set)
        if want is None:
            return []
        order = [r["id"] for r in self.db.all("SELECT id FROM campaigns ORDER BY created_at DESC")]
        return [cid] + [o for o in order if o != cid and circ.get((o, case_id), {}).get(gate_set) == want]

    def _seeds_elsewhere(self, cid: str, case_id: str, gate_set: str, accepted_only: bool = False) -> dict:
        """seed -> campaign, for the seeds other campaigns issued (or, with accepted_only, sampled in an
        accepted result) on cid's circuit of `case_id` in `gate_set`."""
        circ = self._circuits()
        want = circ.get((cid, case_id), {}).get(gate_set)
        if want is None:
            return {}
        sql = ("SELECT campaign, seed, gate_set FROM task_results WHERE case_id=? AND campaign<>? AND status='accepted'"
               if accepted_only else "SELECT campaign, seed, gate_set FROM task_claims WHERE case_id=? AND campaign<>?")
        out: dict = {}
        for r in self.db.all(sql, (case_id, cid)):
            if r["seed"] is not None and circ.get((r["campaign"], case_id), {}).get(
                    r["gate_set"] or DEFAULT_GATE_SET) == want:
                out.setdefault(int(r["seed"]), r["campaign"])
        return out

    def _accepted(self, cid: str, case_id: str) -> list:
        """The accepted results of a case's circuits, oldest first, each with its variant and the
        campaign it was submitted to: those submitted to cid, and those submitted to any other campaign
        whose same case has the same circuit in the result's gate set.  Of two accepted results of one
        circuit with one seed (campaigns sharing a seed base, before claims skipped such seeds) only the
        first counts: it is one draw."""
        circ = self._circuits()
        out: list = []
        drawn: set = set()
        for r in self.db.rows("SELECT id, campaign, case_id, person, person_name, shots, errors, seed, gate_set, "
                              "variant, decoder_name, decoder_version, decoder_config, source_sha256, result, "
                              "created_at FROM task_results WHERE status='accepted' AND case_id=? "
                              "ORDER BY created_at, id", (case_id,)):
            gs = r["gate_set"] or DEFAULT_GATE_SET
            if r["campaign"] != cid:
                want = circ.get((cid, r["case_id"]), {}).get(gs)
                if want is None or circ.get((r["campaign"], r["case_id"]), {}).get(gs) != want:
                    continue
            if r["seed"] is not None:
                draw = (r["case_id"], gs, int(r["seed"]))
                if draw in drawn:
                    continue
                drawn.add(draw)
            doc = json.loads(r["result"])
            dec = (doc.get("decoder") or {})
            out.append({
                "id": r["id"], "campaign": r["campaign"], "person": r["person"], "by": r["person_name"],
                "shots": int(r["shots"]), "errors": int(r["errors"]), "seed": r["seed"], "gate_set": r["gate_set"],
                "vid": r["variant"], "created_at": r["created_at"],
                "decoder": {"name": r["decoder_name"], "version": r["decoder_version"],
                            "config": json.loads(r["decoder_config"] or "{}"),
                            "description": dec.get("description"), "url": dec.get("url"),
                            "source": dec.get("source")},
                # what drew the shots: "sinter" (several processes, unseeded) or "stim" (the seed's own draw),
                # None for a result from before run.py said (the seeded sampler)
                "sampler": (doc.get("sampler") or {}).get("name") if isinstance(doc.get("sampler"), dict) else None,
                "source_sha256": r["source_sha256"]})
        return out

    def _is_reference(self, spec: dict, gate_set: str, decoder: dict) -> bool:
        d = spec["decoder"]
        return (gate_set == DEFAULT_GATE_SET and decoder["name"] == d["name"]
                and _canon(decoder.get("config") or {}) == _canon(d.get("config") or {}))

    def _variants(self, cid: str, spec: dict, results: list) -> list:
        """Every variant of a case with results: its key, whether it is the reference, its pooled status
        and its reproduction zip.  The reference variants first, then by shots."""
        by: dict = {}
        for r in results:
            by.setdefault(r["vid"], []).append(r)
        out = []
        for vid, rs in by.items():
            first = rs[0]
            dec = dict(first["decoder"])
            dec["source"] = _source_summary(dec.get("source"))
            if dec["name"] in SHIPPED_DECODERS:
                dec = {k: dec[k] for k in ("name", "version", "config")}
            st = pool(spec, rs)
            out.append({"vid": vid, "gate_set": first["gate_set"], "decoder": dec,
                        "reference": self._is_reference(spec, first["gate_set"], first["decoder"]), **st,
                        "zip": f"/v1/campaigns/{cid}/cases/{spec['id']}/variants/{vid}.zip"})
        out.sort(key=lambda v: (not v["reference"], -v["shots"], v["vid"]))
        return out

    def _case_status(self, cid: str, spec: dict, results: list, shards: int) -> dict:
        """A case as GET shows it: the reference variant's status at the top, every variant below, and
        the campaigns its accepted results were submitted to (in the order of their first result)."""
        variants = self._variants(cid, spec, results)
        ref = next((v for v in variants if v["reference"]), None)
        top = ({k: v for k, v in ref.items() if k not in ("vid", "gate_set", "decoder", "reference", "zip")}
               if ref else pool(spec, []))
        camps: list = []
        for r in results:
            if r.get("campaign", cid) not in camps:
                camps.append(r.get("campaign", cid))
        return {"id": spec["id"], **top, "campaigns": camps, "reference_vid": ref["vid"] if ref else None,
                "reference": {"gate_set": DEFAULT_GATE_SET, "decoder": {"name": spec["decoder"]["name"],
                                                                       "config": spec["decoder"].get("config") or {},
                                                                       "version": "any"}},
                "gate_sets": sorted(case_gate_sets(spec)), "gate_sets_refused": spec.get("gate_sets_refused") or {},
                "shards_issued": shards, "variants": variants}

    def _stamps(self, cid: str) -> dict:
        """case -> (how many accepted results its case id has in whatever campaign, the newest one's time).
        Results are only ever added and manifests never change, so while a case's stamp stands so does all
        that is computed from its results.  Read before the results: one that arrives in between is seen by
        the next call."""
        return {r["case_id"]: (int(r["n"]), r["m"]) for r in self.db.rows(
            "SELECT case_id, COUNT(*) AS n, MAX(created_at) AS m FROM task_results WHERE status='accepted' AND "
            "case_id IN (SELECT case_id FROM campaign_cases WHERE campaign=?) GROUP BY case_id", (cid,))}

    def _kept_json(self, what: str, cid: str, make, shards: bool = False) -> list:
        """[(case, bytes)] of a campaign in its order: `make(spec, shards issued)` of each case as JSON, made
        again only for a case whose stamp (with `shards`, or whose number of issued shards) changed.  Kept for
        the MAX_KEPT campaigns read last."""
        caches = self.__dict__.setdefault("_json_cache", {})
        kept = caches.pop((what, cid), None) or {}
        caches[(what, cid)] = kept                               # the last one read is last to go
        while len(caches) > MAX_KEPT:
            caches.pop(next(iter(caches)))
        stamps = self._stamps(cid)
        out = []
        for r in self.db.rows("SELECT case_id, shards FROM campaign_cases WHERE campaign=? ORDER BY position", (cid,)):
            i, n = r["case_id"], int(r["shards"])
            stamp = (stamps.get(i), n if shards else 0)
            if i not in kept or kept[i][0] != stamp:
                kept[i] = (stamp, _wire(make(self._case(cid, i)["spec"], n)))
            out.append((i, kept[i][1]))
        return out

    def _summary(self, cid: str) -> tuple:
        """(cases, counts of each status, reached) of a campaign: what the list of campaigns says of it.

        Each case's status is kept with its stamp (`_stamps`) and computed again only when that changed: the
        list is asked for by every open page, and computing every case of every campaign from every result
        took seconds once the campaigns held hundreds of thousands of results."""
        kept = self.__dict__.setdefault("_summary_cache", {}).setdefault(cid, {})
        stamps = self._stamps(cid)
        ids = [r["case_id"] for r in self.db.all(
            "SELECT case_id FROM campaign_cases WHERE campaign=? ORDER BY position", (cid,))]
        stale = [i for i in ids if i not in kept or kept[i][0] != stamps.get(i, (0, None))]
        for case_id in stale:
            s = self._case_status(cid, self._case(cid, case_id)["spec"], self._accepted(cid, case_id), 0)
            kept[case_id] = (stamps.get(case_id, (0, None)), s["status"],
                             s["status"] == "unfinished" and bool(s["progress"]["target_reached"]))
        counts = {"finished": 0, "unfinished": 0, "disputed": 0}
        reached = 0
        for i in ids:
            counts[kept[i][1]] += 1
            reached += kept[i][2]
        return len(ids), counts, reached

    def _facts(self, cid: str) -> tuple:
        """(kind, of, seed base, recorded rows) of a campaign, read once (a manifest never changes once loaded)."""
        cache = self.__dict__.setdefault("_facts_cache", {})
        if cid not in cache:
            m = json.loads(self._manifest_text(cid))
            cache[cid] = (m.get("kind", "goal3"), m.get("of"), int(m["seed_base"]), len(m.get("recorded") or []))
        return cache[cid]

    def campaigns(self, kind: str = "goal3") -> dict:
        """The campaigns of a kind (`all`: every one), newest first.  The default is the board's kind, the
        only one every client written before kinds knows.  Beside the counts of each status, `reached` is
        the unfinished cases whose pooled results already reached the target: each waits only for more
        people (`min_contributors`), so a study's bar can show one person's work (the project lead,
        2026-12-13: "you should also show the progress change if only one person make submission")."""
        if kind != "all" and kind not in KINDS:
            raise OfficialError("bad_request", f"kind must be all or one of {', '.join(KINDS)}", 400)
        out = []
        for row in self.db.all("SELECT id, title, manifest_sha256, created_at, closed_at, closed_reason FROM campaigns "
                               "ORDER BY created_at DESC"):
            k, of, _, recorded = self._facts(row["id"])
            if kind != "all" and k != kind:
                continue
            cases, counts, reached = self._summary(row["id"])
            out.append({"id": row["id"], "title": row["title"], "created_at": row["created_at"],
                        "manifest_sha256": row["manifest_sha256"], "cases": cases, "counts": counts,
                        "reached": reached, "kind": k, **({"of": of} if of else {}),
                        # a reproduction's recorded rows: results that are no cases (RECORDED ROWS)
                        **({"recorded": recorded} if recorded else {}), **self._closed(row)})
        return {"campaigns": out}

    def rates_body(self, cid: str) -> list:
        """Every case's pooled rate in each of its gate sets, judged by the case's own decoder (any version;
        the variant with the most shots, as a claim judges it), in a few numbers:
        `{case: {gate set: [shots, errors, per round, its 95% low, its 95% high, [contributors], status]}}`,
        as the pieces of the JSON sent."""
        c = self._campaign(cid)

        def make(spec: dict, _shards: int) -> dict:
            mine = {}
            acc = self._accepted(c["id"], spec["id"])
            for gs in case_gate_sets(spec):
                own = [x for x in acc if (x["gate_set"] or DEFAULT_GATE_SET) == gs
                       and x["decoder"]["name"] == spec["decoder"]["name"]
                       and _canon(x["decoder"]["config"]) == _canon(spec["decoder"].get("config") or {})]
                by: dict = {}
                for x in own:
                    by.setdefault(x["vid"], []).append(x)
                lead = max(by.values(), key=lambda rs: sum(x["shots"] for x in rs), default=[])
                st = pool(spec, lead)
                rt = st["rate"]
                mine[gs] = [st["shots"], st["errors"], rt["per_round"], rt["per_round_lo"], rt["per_round_hi"],
                            list(st["contributors"]), st["status"]]
            return mine
        head = {"campaign": c["id"], "kind": self._facts(c["id"])[0], **self._closed(c)}
        cases = [_wire(i) + b":" + b for i, b in self._kept_json("rates", c["id"], make)]
        return [_wire(head)[:-1] + b',"rates":{', *_joined(cases), b"}}"]

    def rates(self, cid: str) -> dict:
        return json.loads(b"".join(self.rates_body(cid)))

    def campaign_body(self, cid: str) -> list:
        """A campaign's manifest and every case's status, as the pieces of the JSON sent: the manifest's own
        text and each case's kept bytes, never all of it as objects."""
        c = self._campaign(cid)

        def make(spec: dict, shards: int) -> dict:
            return self._case_status(c["id"], spec, self._accepted(c["id"], spec["id"]), shards)
        cases = [b for _, b in self._kept_json("cases", c["id"], make, shards=True)]
        tail = {"manifest_sha256": c["manifest_sha256"], **self._closed(c)}
        return [b'{"campaign":' + _wire(c["id"]) + b',"manifest":', self._manifest_text(c["id"]).encode("utf-8"),
                b"," + _wire(tail)[1:-1] + b',"cases":[', *_joined(cases), b"]}"]

    def campaign(self, cid: str) -> dict:
        return json.loads(b"".join(self.campaign_body(cid)))

    def _record(self, row: dict) -> dict:
        res = json.loads(row["result"])
        dec = res.get("decoder") if isinstance(res.get("decoder"), dict) else {}
        decl = {k: dec.get(k) for k in ("name", "version", "config", "description", "url") if k in dec}
        if dec.get("source") is not None:
            decl["source"] = _source_summary(dec["source"])
        reasons = json.loads(row["reasons"] or "[]")
        return {"id": row["id"], "campaign": row["campaign"], "case": row["case_id"], "status": row["status"],
                "reasons": reasons, "reason": "; ".join(reasons) or None, "by": row["person_name"],
                "at": row["created_at"], "created_at": row["created_at"],
                "gate_set": row["gate_set"] if row["gate_set"] is not None else res.get("gate_set"),
                "decoder": decl, "variant": row["variant"], "seed": row["seed"], "shots": row["shots"],
                "errors": row["errors"], "result": res}

    def case_record(self, cid: str, case_id: str) -> dict:
        """One case: its variants, EVERY result uploaded for it to this campaign, accepted or not, and
        the accepted results of the same circuit submitted to other campaigns, which it pools (each
        record names its campaign), oldest first."""
        c = self._case(self._campaign(cid)["id"], case_id)
        accepted = self._accepted(c["campaign"], c["case_id"])
        st = self._case_status(c["campaign"], c["spec"], accepted, int(c["shards"]))
        agreement = {rid: a for v in st["variants"] for rid, a in v["agreement"].items()}
        pooled = {r["id"] for r in accepted}
        rows = [r for r in self.db.all("SELECT * FROM task_results WHERE case_id=? AND (campaign=? OR "
                                       "status='accepted') ORDER BY created_at, id", (c["case_id"], c["campaign"]))
                if r["campaign"] == c["campaign"] or r["id"] in pooled]
        results = []
        for r in rows:
            rec = self._record(r)
            if rec["status"] == "accepted":
                rec["agreement"] = agreement.get(rec["id"])
            results.append(rec)
        open_claims = self.db.one("SELECT COUNT(*) AS n FROM task_claims WHERE campaign=? AND case_id=? AND "
                                  "used_at IS NULL AND expires_at>?", (c["campaign"], c["case_id"], _now()))
        return {"campaign": c["campaign"], "case": c["spec"], "open_claims": int(open_claims["n"]),
                **{k: v for k, v in st.items() if k != "id"}, "results": results}

    def campaign_results(self, cid: str, limit: int = 500) -> dict:
        """Every result of a campaign, newest first -- also those naming a case it does not have."""
        c = self._campaign(cid)
        n = self.db.one("SELECT COUNT(*) AS n FROM task_results WHERE campaign=?", (c["id"],))
        rows = self.db.all("SELECT * FROM task_results WHERE campaign=? ORDER BY created_at DESC, id LIMIT ?",
                           (c["id"], max(1, min(int(limit), 2000))))
        return {"campaign": c["id"], "total": int(n["n"]), "results": [self._record(r) for r in rows]}

    def decoder_source(self, sha: str) -> dict:
        """A custom decoder's source as uploaded with an accepted result (kept, never run)."""
        row = self.db.one("SELECT * FROM decoder_sources WHERE sha256=?", (str(sha),))
        if row is None:
            raise OfficialError("not_found", "no decoder source with that SHA-256", 404)
        return {"sha256": row["sha256"], "kind": row["kind"], "filename": row["filename"], "entry": row["entry"],
                "requirement": row["requirement"], "text": row["text"], "bytes": row["bytes"],
                "first_by": row["first_by"], "created_at": row["created_at"],
                "note": "code written by a participant, kept as uploaded and never run by this server: read it "
                        "before running it"}

    # ------------------------------------------------------------------ the kits

    def _kit_file(self, cid: str, kit: dict) -> Path:
        """Where the operator puts a kit: <kits>/<campaign>/<kit.url without its leading kits/>."""
        rel = kit["url"].split("/")
        if rel and rel[0] == "kits":
            rel = rel[1:]
        return Path(self.kits_dir, cid, *rel)

    def kit_path(self, cid: str, case_id: str, gate_set: str = DEFAULT_GATE_SET) -> Path:
        """A case's kit in a gate set, as the operator put it in the kits directory, served only when
        its SHA-256 is the manifest's."""
        c = self._case(self._campaign(cid)["id"], case_id)
        spec = c["spec"]
        v = case_gate_sets(spec).get(gate_set)
        if v is None:
            raise OfficialError("gate_set_unavailable", self._no_gate_set(spec, gate_set), 404)
        p = self._kit_file(c["campaign"], v["kit"])
        if not p.is_file():
            raise OfficialError("no_kit", f"this server holds no {gate_set} kit for {case_id} yet; the manifest's "
                                f"kit.url ({v['kit']['url']}, on the Goal 3 page) is the other place", 404)
        st = p.stat()
        cache = self.__dict__.setdefault("_kit_sha", {})
        key = (str(p), st.st_size, st.st_mtime_ns)
        if key not in cache:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            cache[key] = h.hexdigest()
        if cache[key] != v["kit"]["sha256"]:
            raise OfficialError("kit_mismatch", f"the {gate_set} kit this server holds for {case_id} is not the "
                                "campaign's (its SHA-256 differs from the manifest's): the operator must replace it",
                                409)
        return p

    @staticmethod
    def _no_gate_set(spec: dict, gate_set: str) -> str:
        why = (spec.get("gate_sets_refused") or {}).get(gate_set)
        return (f"{spec['id']} has no {gate_set} circuit" + (f": {why}" if why else "")
                + f" (it has {', '.join(sorted(case_gate_sets(spec)))})")

    # ------------------------------------------------------------------ a variant, for anyone to reproduce

    @staticmethod
    def _command(r: dict, serial: bool = False) -> str:
        """The run.py command that reruns one accepted result.  `serial`: the kit's run.py samples with
        sinter unless told `--serial`, and this result was drawn by the seeded sampler, so the command
        names it (a kit from before sinter has no such flag, and draws by the seed anyway)."""
        dec = r["decoder"]
        cmd = f"python run.py --seed {r['seed']} --shots {r['shots']}" + (" --serial" if serial else "")
        if dec["name"] in SHIPPED_DECODERS:
            cmd += f" --decoder {dec['name']}"
            if dec.get("config"):
                cmd += " --decoder-config '" + _canon(dec["config"]) + "'"
        else:
            src = dec.get("source") or {}
            mod = f"{src.get('filename')}:{src.get('entry', ':').partition(':')[2]}" if src.get("kind") == "file" \
                else src.get("entry")
            cmd += (f" --decoder-module {mod} --decoder-name {dec['name']} --decoder-version '{dec['version']}'"
                    + (" --decoder-config '" + _canon(dec["config"]) + "'" if dec.get("config") else ""))
        return cmd + f" --result result-{r['seed']}.json"

    def variant_zip(self, cid: str, case_id: str, vid: str) -> Path:
        """The reproduction zip of one variant: its gate set's kit, the decoder's file (or its pip
        requirement) when the project does not ship it, and REPRODUCE.md naming who submitted which
        seeds and the command for each.  Built once per (kit, set of results), then kept."""
        c = self._case(self._campaign(cid)["id"], case_id)
        spec = c["spec"]
        rs = [r for r in self._accepted(c["campaign"], c["case_id"]) if r["vid"] == vid]
        if not rs:
            raise OfficialError("unknown_variant", f"{case_id} has no accepted result in a variant {vid!r}", 404)
        gs = rs[0]["gate_set"] or DEFAULT_GATE_SET
        kit_cid, kit = self._kit_of_circuit(c["campaign"], c["case_id"], gs)
        dec = rs[0]["decoder"]
        tag = _sha([case_gate_sets(self._case(kit_cid, c["case_id"])["spec"])[gs]["kit"]["sha256"],
                    [r["id"] for r in rs]])[:16]
        out = self.artifacts / "variant_zips" / c["campaign"] / spec["code"] / spec["point"] / f"{vid}-{tag}.zip"
        if out.is_file():
            return out
        src = None
        if dec["name"] not in SHIPPED_DECODERS:
            row = self.db.one("SELECT * FROM decoder_sources WHERE sha256=?", (rs[0]["source_sha256"],))
            if row is None:
                raise OfficialError("no_source", "this variant's decoder source is not on the server", 404)
            src = row
        buf = io.BytesIO()
        with zipfile.ZipFile(kit) as kz, zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            names = set()
            for info in kz.infolist():
                n = info.filename.replace("\\", "/")
                parts = [p for p in n.split("/") if p not in ("", ".")]
                if info.is_dir() or not parts or n.startswith("/") or ":" in n or ".." in parts:
                    continue
                names.add("/".join(parts))
                z.writestr("/".join(parts), kz.read(info))
            if src is not None and src["kind"] == "file":
                if src["filename"] in names:
                    raise OfficialError("source_clash", f"the decoder file {src['filename']} has a kit file's name",
                                        409)
                z.writestr(src["filename"], src["text"])
            if src is not None and src["kind"] == "pip":
                z.writestr("decoder-requirements.txt", src["requirement"] + "\n")
            # a kit whose run.py samples with sinter by default (2026-12-12) takes --serial for a seeded draw
            serial = "run.py" in names and b'"--serial"' in kz.read("run.py")
            z.writestr("REPRODUCE.md", self._reproduce_md(c["campaign"], spec, gs, vid, dec, src, rs, kit_cid,
                                                          serial=serial))
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_suffix(".part")
        tmp.write_bytes(buf.getvalue())
        os.replace(tmp, out)
        return out

    def _kit_of_circuit(self, cid: str, case_id: str, gate_set: str) -> tuple:
        """(campaign, path) of the kit to reproduce cid's case from: cid's own, or -- when the operator
        pruned a closed campaign's kits -- that of another campaign with the same circuit, newest first."""
        try:
            return cid, self.kit_path(cid, case_id, gate_set)
        except OfficialError as e:
            if e.code != "no_kit":
                raise
            for other in self._sharing(cid, case_id, gate_set)[1:]:
                try:
                    return other, self.kit_path(other, case_id, gate_set)
                except OfficialError:
                    continue
            raise

    def _reproduce_md(self, cid, spec, gs, vid, dec, src, rs, kit_cid=None, serial=False) -> str:
        names = []
        for r in rs:
            if r["by"] not in names:
                names.append(r["by"])
        if src is not None:
            what = (f"`{src['filename']}`" if src["kind"] == "file" else f"the pip package `{src['requirement']}`")
            first = (f"**A custom decoder is code written by {', '.join(names)}: read it before running it.** "
                     f"It is {what} (entry `{src['entry']}`, SHA-256 `{src['sha256']}`); qccd.academy keeps it as "
                     "uploaded and never runs it.")
        else:
            first = (f"The decoder is {dec['name']} {dec['version']}, which run.py ships: nothing in this zip was "
                     "written by a participant.")
        lines = [first, "", f"# Reproduce {spec['id']} ({gs}, {dec['name']} {dec['version']})", "",
                 f"Campaign `{cid}`, case `{spec['id']}` ({spec['family']}, {spec['rounds']} rounds), gate set `{gs}`, "
                 f"variant `{vid}`. The circuit (`circuit.stim`, SHA-256 "
                 f"`{case_gate_sets(spec)[gs]['stim_sha256']}`) and its noise are fixed by the campaign; the decoder "
                 "is the participants' choice:", "",
                 "```json", json.dumps({k: dec.get(k) for k in ("name", "version", "config", "description", "url")
                                        if dec.get(k) is not None}, indent=1), "```", ""]
        if src is not None and src["kind"] == "pip":
            lines += ["Install it after reading it: `pip install -r decoder-requirements.txt`.", ""]
        if kit_cid and kit_cid != cid:
            lines += [f"The kit in this zip is campaign `{kit_cid}`'s: this campaign's own kit is no longer kept, "
                      "and both campaigns compiled this case to the same circuit (the SHA-256 above).", ""]
        lines += ["`pip install -r requirements.txt`, then each command below draws exactly that seed's shots and "
                  "writes the result it should reproduce (stim's samples are reproducible for one seed, one stim "
                  "version and one machine architecture). A result submitted to another campaign sampled the same "
                  "circuit.", ""]
        if any(r.get("sampler") == "sinter" for r in rs):
            lines += ["A result marked *sinter* was sampled on several processes from the operating system's "
                      "entropy, where the seed is only the shard's number: its command draws a fresh sample of as "
                      "many shots, to be compared by its 95% interval, not shot for shot.", ""]
        lines += [
                  "| submitted by | campaign | when (UTC) | seed | shots | errors | command |",
                  "|---|---|---|---|---|---|---|"]
        for r in rs:
            when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(r["created_at"]))
            by_sinter = r.get("sampler") == "sinter"
            lines.append(f"| {r['by']} | {r.get('campaign', cid)} | {when} | {r['seed']}{' (sinter)' if by_sinter else ''} | "
                         f"{r['shots']} | {r['errors']} | `{self._command(r, serial and not by_sinter)}` |")
        return "\n".join(lines) + "\n"

    # ------------------------------------------------------------------ who writes

    def task_person(self, token: str | None, client_host: str | None, grant) -> dict:
        """The person a claim or result is credited to: an account key's account, an operator token's
        own name, or the account a site grant of purpose "tasks" names."""
        from .accounts import GrantError, verify_grant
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

    @staticmethod
    def _lead(spec: dict, accepted: list, gs: str) -> list:
        """The case's results in its own decoder's variant in gate set `gs` (any version) with the most
        shots: what a claim judges the case by."""
        own = [r for r in accepted if r["gate_set"] == gs and r["decoder"]["name"] == spec["decoder"]["name"]
               and _canon(r["decoder"]["config"]) == _canon(spec["decoder"].get("config") or {})]
        by: dict = {}
        for r in own:
            by.setdefault(r["vid"], []).append(r)
        return max(by.values(), key=lambda rs: sum(r["shots"] for r in rs), default=[])

    def claim_task(self, cid: str, person: dict, case_id: str | None = None,
                   gate_set: str | None = None, waiting_ok: bool = True) -> dict:
        """A shard for this person in a gate set (default ms): one seed of a case, reserved for 24
        hours.  Without a case, the unfinished case that most needs one in that gate set -- judged by
        its variant with the case's own decoder -- the fewest contributors, then the fewest shots (each
        counting the claims still open on it), never one the person already holds an open claim on.

        Never a shard, picked for the person, of a case that has reached its target (errors or max_shots)
        with this person among its contributors: what it waits for is another person, and more of the same
        person's shards only add tests (the project lead, 2026-12-17; one contributor had sampled 33 shards
        of one case, claiming every case again and again).  A case named alone takes the claim all the same
        (for another decoder, say), unless `waiting_ok` is False: a batch (`claim_tasks`) passes that."""
        gs = gate_set or DEFAULT_GATE_SET
        if gs not in GATE_SETS:
            raise OfficialError("bad_request", f"gate_set must be one of {', '.join(GATE_SETS)}", 400)
        camp = self._campaign(cid)
        if camp.get("closed_at") is not None:
            raise OfficialError("campaign_closed", f"the campaign {camp['id']} is closed to new claims: "
                                f"{camp.get('closed_reason') or 'the operator closed it'}", 409)
        now = _now()
        if case_id is not None:
            c = self._case(camp["id"], case_id)
            if gs not in case_gate_sets(c["spec"]):
                raise OfficialError("gate_set_unavailable", self._no_gate_set(c["spec"], gs), 409)
            if not waiting_ok:
                lead = self._lead(c["spec"], self._accepted(camp["id"], c["case_id"]), gs)
                st = pool(c["spec"], lead)
                waits = st["progress"]["target_reached"] and person["id"] in {r["person"] for r in lead}
            if not waiting_ok and waits:
                raise OfficialError("reached_from_you", f"{c['case_id']} has reached its target in {gs} with your "
                                    "results among them: it waits for another person's", 409)
        else:
            mine = {r["case_id"] for r in self.db.all(
                "SELECT case_id FROM task_claims WHERE campaign=? AND person=? AND used_at IS NULL AND expires_at>?",
                (camp["id"], person["id"], now))}
            pending: dict = {}
            for r in self.db.all("SELECT case_id, person, shots FROM task_claims WHERE campaign=? AND gate_set=? AND "
                                 "used_at IS NULL AND expires_at>?", (camp["id"], gs, now)):
                p = pending.setdefault(r["case_id"], {"people": set(), "shots": 0})
                p["people"].add(r["person"])
                p["shots"] += int(r["shots"])
            best = None
            for pos, (spec, _) in enumerate(self._specs(camp["id"])):
                cid_ = spec["id"]
                if gs not in case_gate_sets(spec) or cid_ in mine:
                    continue
                # the case's own decoder in this gate set (any version): the variant with the most shots
                lead = self._lead(spec, self._accepted(camp["id"], cid_), gs)
                st = pool(spec, lead)
                if st["status"] != "unfinished":
                    continue
                if st["progress"]["target_reached"] and person["id"] in {r["person"] for r in lead}:
                    continue                    # it waits for another person's results, not more of these
                p = pending.get(cid_, {"people": set(), "shots": 0})
                people = {r["person"] for r in lead} | p["people"]
                key = (len(people), st["shots"] + p["shots"], pos)
                if best is None or key < best[0]:
                    best = (key, cid_)
            if best is None:
                raise OfficialError("nothing_to_claim", f"no unfinished case needs a {gs} shard from you now (every "
                                    "case is finished, disputed, lacks that gate set, or is already claimed by you)",
                                    409)
            c = self._case(camp["id"], best[1])
        spec = c["spec"]
        v = case_gate_sets(spec)[gs]
        shots = int(spec["target"]["shard_shots"])
        base = self._facts(camp["id"])[2] * SEED_STRIDE
        # seeds another campaign issued on this very circuit (campaigns built on one day share a seed base)
        taken = self._seeds_elsewhere(camp["id"], c["case_id"], gs)
        claim_id = "tc_" + secrets.token_hex(8)
        with self.db.tx() as db:
            # take the case's next n (one sequence across gate sets): the update locks the row until
            # this commits, so two claims never read the same n (SQLite: BEGIN IMMEDIATE; PostgreSQL:
            # the row lock); an n whose seed the same circuit already drew elsewhere is passed over
            while True:
                db.execute("UPDATE campaign_cases SET shards=shards+1 WHERE campaign=? AND case_id=?",
                           (camp["id"], c["case_id"]))
                n = int(db.one("SELECT shards FROM campaign_cases WHERE campaign=? AND case_id=?",
                               (camp["id"], c["case_id"]))["shards"]) - 1
                if n >= SEED_STRIDE:
                    raise OfficialError("seeds_exhausted", f"{c['case_id']} has issued all its seeds", 409)
                if base + n not in taken:
                    break
            db.execute("INSERT INTO task_claims(id, campaign, case_id, shard, seed, shots, person, person_name, "
                       "uploader, created_at, expires_at, gate_set) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                       (claim_id, camp["id"], c["case_id"], n, base + n, shots, person["id"], person["name"],
                        person.get("uploader"), now, now + CLAIM_TTL_S, gs))
        return {"claim": claim_id, "campaign": camp["id"], "case": c["case_id"], "gate_set": gs, "seed": base + n,
                "shots": shots, "expires": now + CLAIM_TTL_S, "by": person["name"],
                "kit": {**v["kit"], "download": f"/v1/campaigns/{camp['id']}/kits/{c['case_id']}.zip?gate_set={gs}"},
                "decoder": spec["decoder"], "stim_sha256": v["stim_sha256"],
                **({"clifft_sha256": v["clifft_sha256"], "sampler": "clifft"} if v.get("clifft_sha256") else {}),
                "command": f"python run.py --seed {base + n} --shots {shots} --result result.json"}

    def claim_tasks(self, cid: str, person: dict, gate_set: str | None = None, cases=None) -> dict:
        """One shard of each of many cases in one gate set (default ms): of every case named in `cases`, or
        with none, of every case of the campaign that has the gate set and that the person holds no open
        claim on in it.  Each claim is claim_task's own, with its checks and limits.  A case that cannot be
        claimed is listed under `skipped` with why; a limit reached stops the batch, and the cases left are
        skipped with that reason."""
        gs = gate_set or DEFAULT_GATE_SET
        if gs not in GATE_SETS:
            raise OfficialError("bad_request", f"gate_set must be one of {', '.join(GATE_SETS)}", 400)
        camp = self._campaign(cid)
        if camp.get("closed_at") is not None:
            raise OfficialError("campaign_closed", f"the campaign {camp['id']} is closed to new claims: "
                                f"{camp.get('closed_reason') or 'the operator closed it'}", 409)
        skipped: list = []
        if cases is None:
            held = {r["case_id"] for r in self.db.all(
                "SELECT case_id FROM task_claims WHERE campaign=? AND person=? AND gate_set=? AND used_at IS NULL "
                "AND expires_at>?", (camp["id"], person["id"], gs, _now()))}
            todo = []
            for spec, _ in self._specs(camp["id"]):
                if gs not in case_gate_sets(spec):
                    skipped.append({"case": spec["id"], "code": "gate_set_unavailable",
                                    "reason": self._no_gate_set(spec, gs)})
                elif spec["id"] in held:
                    skipped.append({"case": spec["id"], "code": "already_claimed",
                                    "reason": f"you hold an open claim on it in {gs} already"})
                else:
                    todo.append(spec["id"])
        else:
            if not (isinstance(cases, list) and cases and all(isinstance(c, str) and 0 < len(c) <= 200 for c in cases)):
                raise OfficialError("bad_request", "cases must be a list of case ids (<code>/<point>)", 400)
            if len(cases) > MAX_BATCH:
                raise OfficialError("too_large", f"at most {MAX_BATCH} cases in one batch", 413)
            todo = list(dict.fromkeys(cases))
        claims: list = []
        # a batch, of every case or of the cases named, passes over those that wait only for another person
        for i, case in enumerate(todo):
            try:
                claims.append(self.claim_task(camp["id"], person, case, gs, waiting_ok=False))
            except OfficialError as e:
                if e.code == "campaign_closed":
                    skipped += [{"case": c, "code": e.code, "reason": str(e)} for c in todo[i:]]
                    break
                skipped.append({"case": case, "code": e.code, "reason": str(e)})
        return {"campaign": camp["id"], "gate_set": gs, "claims": claims, "skipped": skipped}

    # ------------------------------------------------------------------ results

    def submit_result(self, cid: str, person: dict, result) -> dict:
        """Check one uploaded result against its case, its gate set and the person's claim, and keep it
        either way.  A custom decoder's source is kept (deduplicated, never run) with an accepted one."""
        camp = self._campaign(cid)
        if not isinstance(result, dict):
            raise OfficialError("bad_request", "the body must be {\"result\": {...}}", 400)
        now = _now()
        reasons: list = []
        case_id = result.get("case") if isinstance(result.get("case"), str) else ""
        seed, shots, errors = result.get("seed"), result.get("shots"), result.get("errors")
        gs = result.get("gate_set")
        spec = None
        if result.get("schema") != RESULT_SCHEMA:
            reasons.append(f"schema must be {RESULT_SCHEMA!r}")
        if result.get("campaign") != camp["id"]:
            reasons.append(f"its campaign is {result.get('campaign')!r}, not {camp['id']!r}")
        if gs not in GATE_SETS:
            reasons.append(f"it must name its gate_set ({' or '.join(GATE_SETS)}), the circuit it sampled")
            gs = None
        row = self.db.one("SELECT spec FROM campaign_cases WHERE campaign=? AND case_id=?", (camp["id"], case_id))
        if row is None:
            reasons.append(f"the campaign has no case {case_id!r}")
        else:
            spec = json.loads(row["spec"])
            if gs is not None:
                v = case_gate_sets(spec).get(gs)
                if v is None:
                    reasons.append(self._no_gate_set(spec, gs))
                elif result.get("stim_sha256") != v["stim_sha256"]:
                    reasons.append(f"its stim_sha256 is not the case's {gs} circuit: it sampled another circuit")
                elif v.get("clifft_sha256"):
                    # the case's noise model leaks: only a sampler of leakage, on the kit's circuit.clifft, draws it
                    drew = result.get("sampler") if isinstance(result.get("sampler"), dict) else {}
                    if result.get("clifft_sha256") != v["clifft_sha256"]:
                        reasons.append(f"its clifft_sha256 is not the case's {gs} circuit.clifft: this case's noise "
                                       "model leaks, and a shard must sample circuit.clifft (the kit's run.py does)")
                    elif drew.get("name") not in LEAK_SAMPLERS:
                        reasons.append("it was not sampled by Clifft or ScaLERQEC: this case's noise model leaks, "
                                       "which stim and sinter cannot simulate (the kit's run.py samples "
                                       "circuit.clifft with Clifft, or with `--sampler scalerqec`)")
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
            elif gs is not None and (claim["gate_set"] or DEFAULT_GATE_SET) != gs:
                reasons.append(f"its seed was claimed for the {claim['gate_set']} circuit, not {gs}")
                claim = None
            elif gs is not None:
                other = self._seeds_elsewhere(camp["id"], case_id, gs, accepted_only=True).get(int(seed))
                if other is not None:
                    reasons.append(f"its seed was already drawn on this circuit by an accepted result in {other}, "
                                   "which this case pools: the same draw twice is not a second shard (claim again "
                                   "for a fresh seed)")
                    claim = None
        if not _is_int(shots):
            reasons.append("its shots is not an integer")
        elif claim is not None and shots != int(claim["shots"]):
            reasons.append(f"its shots ({shots}) are not the claim's ({claim['shots']})")
        if not _is_int(errors) or not _is_int(shots) or not 0 <= errors <= shots:
            reasons.append("its errors must be an integer between 0 and its shots")
        dec = _check_decoder(result.get("decoder"), reasons)
        status = "rejected" if reasons else "accepted"
        src = (dec or {}).get("source")

        def kept(accepted: bool) -> str:
            """What is kept of the result: all of it but a decoder file's text, which an accepted
            result's source keeps in decoder_sources (`stored`: fetch it there)."""
            out = dict(result)
            if isinstance(result.get("decoder"), dict):
                d = dict(result["decoder"])
                if isinstance(d.get("source"), dict):
                    s = src or d["source"]
                    d["source"] = {k: s.get(k) for k in ("kind", "filename", "requirement", "entry", "sha256")
                                   if s.get(k) is not None}
                    if accepted and src:
                        d["source"]["stored"] = True
                out["decoder"] = d
            return _canon(out)
        if len(kept(False)) > 16384:
            raise OfficialError("too_large", "a result (without its decoder file) is a few hundred bytes; this one is "
                                "over 16 KB", 413)
        vid = None
        if status == "accepted":
            vid = variant_id(variant_key(gs, dec["name"], dec["version"], dec["config"], (src or {}).get("sha256")))
        rid = "tr_" + secrets.token_hex(8)
        with self.db.tx() as db:
            if status == "accepted":
                cur = db.execute("UPDATE task_claims SET used_at=? WHERE id=? AND used_at IS NULL", (now, claim["id"]))
                if getattr(cur, "rowcount", 1) == 0:
                    status, reasons, vid = "rejected", ["its seed is already used by an accepted result"], None
            if status == "accepted" and src:
                db.execute("INSERT INTO decoder_sources(sha256, kind, filename, entry, requirement, text, bytes, "
                           "first_by, created_at) VALUES(?,?,?,?,?,?,?,?,?) ON CONFLICT (sha256) DO NOTHING",
                           (src["sha256"], src["kind"], src.get("filename"), src["entry"], src.get("requirement"),
                            src.get("text"), len((src.get("text") or "").encode("utf-8")), person["name"], now))
            ok = status == "accepted"
            db.execute("INSERT INTO task_results(id, campaign, case_id, claim, seed, shots, errors, person, person_name, "
                       "uploader, status, reasons, result, created_at, gate_set, decoder_name, decoder_version, "
                       "decoder_config, source_sha256, variant) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (rid, camp["id"], case_id[:200], claim["id"] if claim and ok else None,
                        seed if _is_int(seed) and abs(seed) < 2 ** 63 else None,
                        shots if _is_int(shots) and abs(shots) < 2 ** 63 else None,
                        errors if _is_int(errors) and abs(errors) < 2 ** 63 else None,
                        person["id"], person["name"], person.get("uploader"), status, json.dumps(reasons),
                        kept(ok), now, gs, dec["name"] if dec else None, dec["version"] if dec else None,
                        _canon(dec["config"]) if dec else None, (src or {}).get("sha256") if ok else None, vid))
        rec = self._record(self.db.one("SELECT * FROM task_results WHERE id=?", (rid,)))
        if spec is not None:
            st = self._case_status(camp["id"], spec, self._accepted(camp["id"], case_id), 0)
            v = next((x for x in st["variants"] if x["vid"] == vid), None)
            if v is not None:
                rec["agreement"] = v["agreement"].get(rid)
                rec["variant_status"] = {k: v[k] for k in ("vid", "reference", "status", "shots", "errors", "rate",
                                                           "contributors", "progress", "zip")}
            rec["case_status"] = {k: st[k] for k in ("status", "shots", "errors", "rate", "contributors", "progress",
                                                     "reference_vid")}
        return rec

    def submit_results(self, cid: str, person: dict, results, sources=None) -> dict:
        """Many results in one request (a gate set's every case, say), in order: each is submit_result's own,
        checked and kept on its own.  `sources` ({sha256: text}) carries a decoder file once for every
        result that names it: a result whose decoder source is a file with that SHA-256 and no text takes
        its text from there (submit_result then checks the text against the SHA-256 as ever).  A result the
        server cannot take at all (not an object, too large) is listed with its error and the rest go on."""
        camp = self._campaign(cid)
        if not isinstance(results, list) or not results:
            raise OfficialError("bad_request", 'the body must be {"results": [{...}, ...]}', 400)
        if len(results) > MAX_BATCH:
            raise OfficialError("too_large", f"at most {MAX_BATCH} results in one batch", 413)
        if sources is None:
            sources = {}
        if not (isinstance(sources, dict) and all(isinstance(k, str) and _HEX64.fullmatch(k) and isinstance(v, str)
                                                  for k, v in sources.items())):
            raise OfficialError("bad_request", "sources must be {sha256: the decoder file's text}", 400)

        def case_of(r):
            return r.get("case") if isinstance(r, dict) and isinstance(r.get("case"), str) else None
        out: list = []
        for i, res in enumerate(results):
            if isinstance(res, dict) and sources:
                res = _with_source(res, sources)
            try:
                out.append({"index": i, **self.submit_result(camp["id"], person, res)})
            except OfficialError as e:
                out.append({"index": i, "status": "error", "code": e.code, "reason": str(e), "case": case_of(res)})
        n = {k: sum(1 for r in out if r["status"] == k) for k in ("accepted", "rejected", "error", "not_submitted")}
        return {"campaign": camp["id"], "results": len(results), **n, "records": out}


def _with_source(res: dict, sources: dict) -> dict:
    """The result with its decoder file's text from the batch's `sources`, when it names a file by SHA-256
    and carries no text of its own; otherwise the result as it is."""
    dec = res.get("decoder")
    src = dec.get("source") if isinstance(dec, dict) else None
    if not (isinstance(src, dict) and src.get("kind") == "file" and not src.get("text")
            and isinstance(src.get("sha256"), str) and src["sha256"] in sources):
        return res
    return {**res, "decoder": {**dec, "source": {**src, "text": sources[src["sha256"]]}}}
