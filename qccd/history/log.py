"""The update log: every change says, in a few words, what it changed and why.

A change reaches `main` as one pull request, squashed into one commit whose message is the pull
request's title and description.  The description carries the log, its lines in one paragraph:

    Keywords: Noise model, Physics & timing
    Why: Price what a schedule does, not only its gates, with cited numbers and channels stim can sample
    What: Adds qccd-noise@2 (idle and transport dephasing, n-bar floor, readout crosstalk, reset error)
    Contributor: Jane Doe            (only when the pull request's author is not the person)
    Contributor: Jane Doe, John Roe  (a joint contribution: every person, comma-separated)

`Keywords` names one to three of `keywords.txt` (a new keyword is added there in the same
change).  `Why` and `What` are one short sentence each.  The contributor is a PERSON: the
author by default, never an AI agent; a change an agent made in its own name says who it
worked for with `Contributor:`.  A joint contribution names every person, comma-separated
(the page lists the update under each).  The time is the commit's author date.

Commits from before the rule have their log in `backfill.jsonl`, keyed by the full hash;
a commit that reached `main` without its log gets a line there too ("late").  The commits on a
branch need none: they are squashed.  The Update History page (qccd/site/history.py) lists
what is on `main`.

    python qccd/history/log.py check-pr         the pull request in PR_TITLE, PR_BODY, PR_AUTHOR (CI)
    python qccd/history/log.py check [REV]      every commit on main under the rule has its log (CI)
    python qccd/history/log.py show [WORDS]     the history, newest first, filtered by words
    python qccd/history/log.py template         the lines to paste into a description

Standard library only: the check runs before anything is installed.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
KEYWORDS = HERE / "keywords.txt"
BACKFILL = HERE / "backfill.jsonl"
#: this file: the commit that added it is the one from which every commit carries its log
RULE_FILE = "qccd/history/log.py"

FIELDS = ("Keywords", "Why", "What", "Contributor")
MAX_KEYWORDS = 3
MAX_TEXT = 200

#: an author name that is an AI agent or a bot, never a contributor
AGENT = re.compile(r"\b(claude|codex|chatgpt|gpt[-\s]?\d\w*|copilot|cursor|devin|gemini|anthropic|openai|"
                   r"assistant|ai[-\s]agent|bot)\b|\[bot\]", re.I)
#: the spellings one person's commits carry, as the page names them
NAMES = {"johnye": "John Ye", "John ye": "John Ye"}

TEMPLATE = """Keywords: <one to three of qccd/history/keywords.txt, comma-separated>
Why: <the motivation, one short sentence>
What: <what changed, one short sentence>"""

HOWTO = f"""A pull request's description carries a short update log, its lines in one paragraph:

{TEMPLATE}

Add "Contributor: <name>" only when the pull request's author is not the person behind the change
(an AI agent is never the contributor: name the human who used it); a joint contribution names
every person, comma-separated ("Contributor: Jane Doe, John Roe").  The keywords are listed in
qccd/history/keywords.txt (a new one is added there in the same change).  The log is shown on
the website's Update History page.  See CLAUDE.md, "Update log"."""


# ---------------------------------------------------------------- keywords

def load_keywords(path: Path = KEYWORDS) -> dict[str, str]:
    """keyword -> what it covers, in the file's order."""
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        name, _, about = line.partition("|")
        out[name.strip()] = about.strip()
    return out


def canonical_keyword(word: str, known: dict[str, str]) -> str | None:
    """The vocabulary's spelling of `word` (case and spacing ignored), or None."""
    key = re.sub(r"\s+", " ", word.strip()).lower()
    return next((k for k in known if k.lower() == key), None)


# ---------------------------------------------------------------- one message

def clean_message(text: str) -> str:
    """A commit message as git stores it: no comment lines, nothing below the scissors."""
    lines = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if re.match(r"^# -+ >8 -+", line):
            break
        if line.startswith("#"):
            continue
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def trailers(message: str) -> dict[str, str]:
    """The log's fields: the last paragraph with a `Keywords:` line.  Other lines, such as
    Co-Authored-By, may sit beside them, and other paragraphs may follow: GitHub puts a squashed
    commit's co-authors below the description.  GitHub also wraps a description at 72 characters as
    it merges, so a line that names no field goes on with the one above it."""
    paras = [p for p in re.split(r"\n\s*\n", clean_message(message)) if p.strip()][1:]   # not the subject
    log = next((p for p in reversed(paras) if re.search(r"^\s*Keywords\s*:", p, re.M | re.I)), "")
    out: dict[str, str] = {}
    name = None
    for line in log.split("\n"):
        m = re.match(r"^([A-Za-z][A-Za-z-]*)\s*:\s*(.*)$", line.strip())
        field = m and next((f for f in FIELDS if f.lower() == m.group(1).lower()), None)
        if field or (m and "-" in m.group(1)):          # a field of the log, or a line such as Co-Authored-By
            name = field
            if name and m.group(2).strip():
                out[name] = m.group(2).strip()
        elif name in out and line.strip():
            out[name] += " " + line.strip()
    return out


def contributors(name: str) -> list[str]:
    """The people a contributor field names: one, or several for a joint contribution ("A, B", "A and B")."""
    parts = re.split(r",|;|&|\band\b", name or "")
    return [NAMES.get(p.strip(), p.strip()) for p in parts if p.strip()]


def contributor_name(name: str) -> str:
    """The field as the page shows it: each person's name, comma-separated."""
    return ", ".join(contributors(name))


def is_agent(name: str) -> bool:
    return bool(AGENT.search(name or ""))


def problems(message: str, author: str = "", known: dict[str, str] | None = None) -> list[str]:
    """What is wrong with a message's update log ([] when it is right)."""
    known = load_keywords() if known is None else known
    t = trailers(message)
    out = []
    for f in ("Keywords", "Why", "What"):
        if f not in t:
            out.append(f"no '{f}:' line in the update log")
    if "Keywords" in t:
        words = [w for w in re.split(r"[,;]", t["Keywords"]) if w.strip()]
        if not 1 <= len(words) <= MAX_KEYWORDS:
            out.append(f"Keywords: name one to {MAX_KEYWORDS} keywords, not {len(words)}")
        for w in words:
            if canonical_keyword(w, known) is None:
                out.append(f"Keywords: '{w.strip()}' is not in qccd/history/keywords.txt "
                           "(use a listed one, or add its line there in the same change)")
    for f in ("Why", "What"):
        if f in t and len(t[f]) > MAX_TEXT:
            out.append(f"{f}: keep it to one short sentence ({len(t[f])} characters, at most {MAX_TEXT})")
    who = t.get("Contributor") or author
    if "Contributor" in t and any(is_agent(p) for p in contributors(t["Contributor"])):
        out.append(f"Contributor: '{t['Contributor']}' names an AI agent or a bot; name the person who used it")
    elif author and is_agent(author) and "Contributor" not in t:
        out.append(f"the author '{author}' is an AI agent or a bot: add 'Contributor: <the person>'")
    elif not who.strip():
        out.append("no contributor: no author name and no 'Contributor:' line")
    return out


def log_of(message: str, author: str, known: dict[str, str]) -> dict | None:
    """The log a message carries, or None when it carries none that is valid."""
    if problems(message, author, known):
        return None
    t = trailers(message)
    words = [canonical_keyword(w, known) for w in re.split(r"[,;]", t["Keywords"]) if w.strip()]
    return {"keywords": words, "why": t["Why"], "what": t["What"],
            "contributor": contributor_name(t.get("Contributor") or author)}


# ---------------------------------------------------------------- the history

def git(*args: str, repo: Path = ROOT) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True,
                          text=True, encoding="utf-8", errors="replace").stdout


def on_main(repo: Path = ROOT) -> str:
    """The newest commit of this checkout that is on `main`.  What a branch adds is not history yet:
    it is squashed into one commit when it is merged."""
    try:
        return git("merge-base", "HEAD", "origin/main", repo=repo).strip()
    except (subprocess.CalledProcessError, OSError):
        return "HEAD"                    # no remote: an archive or a clone of something else


def load_backfill(path: Path = BACKFILL) -> dict[str, dict]:
    out = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                d = json.loads(line)
                out[d["commit"]] = d
    return out


def commits(rev: str = "HEAD", repo: Path = ROOT) -> list[dict]:
    """Every non-merge commit reachable from `rev`, newest first: hash, author date, author
    name, subject, message."""
    raw = git("log", "--no-merges", "--format=%H%x1f%aI%x1f%an%x1f%s%x1f%B%x1e", rev, repo=repo)
    out = []
    for rec in raw.split("\x1e"):
        rec = rec.strip("\n")
        if not rec:
            continue
        h, when, author, subject, body = rec.split("\x1f", 4)
        out.append({"commit": h, "time": when, "author": author, "subject": subject, "message": body})
    return out


def rule_commit(repo: Path = ROOT, rev: str = "HEAD") -> str | None:
    """The commit that added this file: it and every commit after it carry their log."""
    try:
        added = git("log", "--diff-filter=A", "--format=%H", rev, "--", RULE_FILE, repo=repo).split()
    except subprocess.CalledProcessError:
        return None
    return added[-1] if added else None


def under_rule(rev: str = "HEAD", repo: Path = ROOT) -> set[str]:
    """The non-merge commits made on a branch that already had the rule: the rule's own
    commit and its descendants up to `rev`."""
    rule = rule_commit(repo, rev)
    if not rule:
        return set()
    later = git("rev-list", "--no-merges", "--ancestry-path", f"{rule}..{rev}", repo=repo).split()
    return {rule, *later}


def _first_sentence(text: str) -> str:
    text = " ".join(l.strip() for l in text.split("\n") if l.strip() and not re.match(r"^[\w-]+:\s", l.strip()))
    m = re.match(r"(.{20,}?[.!?])(\s|$)", text)
    s = (m.group(1) if m else text).strip()
    return s if len(s) <= MAX_TEXT else s[:MAX_TEXT - 1].rstrip() + "…"


def history(rev: str | None = None, repo: Path = ROOT) -> list[dict]:
    """Every update reachable from `rev` (what is on `main`, if none is named), newest first.  Each: commit, time, contributor,
    keywords, why, what, subject, and where its log came from: "log" (the message),
    "backfill" (written afterwards, in backfill.jsonl) or "auto" (a commit from before the
    rule that the backfill does not have yet: its subject and first sentence)."""
    rev = rev or on_main(repo)
    known = load_keywords()
    back = load_backfill()
    out = []
    for c in commits(rev, repo):
        log = log_of(c["message"], c["author"], known)
        source = "log"
        if log is None and c["commit"] in back:
            b = back[c["commit"]]
            log = {"keywords": b["keywords"], "why": b["why"], "what": b["what"],
                   "contributor": contributor_name(b.get("contributor") or c["author"])}
            source = "backfill"
        if log is None:
            body = c["message"].split("\n", 1)[1] if "\n" in c["message"] else ""
            log = {"keywords": [], "why": _first_sentence(body), "what": c["subject"],
                   "contributor": contributor_name(c["author"])}
            source = "auto"
        out.append({"commit": c["commit"], "time": c["time"], "subject": c["subject"], "source": source, **log})
    return out


def check_history(rev: str | None = None, repo: Path = ROOT) -> list[str]:
    """Every commit under the rule carries a valid log, in its message or (late) in the
    backfill; every backfill line is well formed."""
    rev = rev or on_main(repo)
    known = load_keywords()
    back = load_backfill()
    out = []
    for h, b in back.items():
        bad = [k for k in b.get("keywords", []) if k not in known]
        if not re.fullmatch(r"[0-9a-f]{40}", h) or not b.get("why") or not b.get("what") or bad \
                or not 1 <= len(b.get("keywords", [])) <= MAX_KEYWORDS:
            out.append(f"backfill.jsonl: the line for {h[:10]} is not a complete log {bad or ''}")
        if b.get("contributor") and is_agent(b["contributor"]):
            out.append(f"backfill.jsonl: {h[:10]} names an AI agent as its contributor")
    ruled = under_rule(rev, repo)
    for c in commits(rev, repo):
        if c["commit"] not in ruled or c["commit"] in back:
            continue
        p = problems(c["message"], c["author"], known)
        if p:
            out.append(f"{c['commit'][:10]} {c['subject'][:60]!r}: " + "; ".join(p))
    return out


# ---------------------------------------------------------------- command line

def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "help"
    if cmd == "check-pr":
        env = os.environ
        # the keywords as this change will have them (a new keyword is added in the same change)
        p = problems(f"{env.get('PR_TITLE', '')}\n\n{env.get('PR_BODY', '')}", env.get("PR_AUTHOR", ""))
        if p:
            print("the description's update log is missing or incomplete\n  - " + "\n  - ".join(p) + "\n\n" + HOWTO)
            return 1
        print("the description carries its update log")
        return 0
    if cmd == "check":
        p = check_history(argv[1] if len(argv) > 1 else None)
        for line in p:
            print(line)
        if p:
            print(f"\n{len(p)} problem(s).  A commit on main without its log gets a line in "
                  "qccd/history/backfill.jsonl:\n" + json.dumps({"commit": "<full hash>", "keywords": ["..."],
                                                                 "why": "...", "what": "...", "late": True}))
            return 1
        print("every commit under the rule carries its update log")
        return 0
    if cmd == "show":
        words = [w.lower() for w in argv[1:]]
        for e in history():
            hay = " ".join([*e["keywords"], e["why"], e["what"], e["contributor"]]).lower()
            if all(w in hay for w in words):
                print(f"{e['time'][:16].replace('T', ' ')}  {e['commit'][:8]}  {e['contributor']:<14} "
                      f"[{', '.join(e['keywords'])}] {e['what']}\n{'':>40}why: {e['why']}")
        return 0
    if cmd == "template":
        print(TEMPLATE)
        return 0
    print(__doc__)
    return 0 if cmd in ("help", "-h", "--help") else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
