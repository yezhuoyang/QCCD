"""The update log (qccd/history) and the Update History page (qccd/site/history.py).

Held here:
  * a message's log is three trailers -- Keywords (one to three known), Why, What -- and the
    contributor is a person: an agent author needs `Contributor:`, and an agent is never one;
  * a pull request is refused without the log in its description, and a branch's own commits
    need none: they are squashed;
  * every commit on main has a log: in its message, or in backfill.jsonl; none is
    left to the page's fallback ("auto"), and every commit after the rule passes the check;
  * the page lists every update with its keywords, links a keyword strand, names no agent
    and no e-mail address, and is a members' page.
"""

from __future__ import annotations

import json
import re
import subprocess
from pathlib import Path

import pytest

from qccd.history import log as hlog
from qccd.site import access, comments_api
from qccd.site import history as hpage

ROOT = Path(__file__).resolve().parent.parent
GOOD = """Noise: dephasing on every idle

Body text.

Keywords: Noise model, Physics & timing
Why: Z-basis boards could not see dephasing
What: a dephasing channel on every idle and every move
Co-Authored-By: Some Agent <noreply@example.com>
"""


def test_a_complete_log_passes():
    assert hlog.problems(GOOD, "Jane Doe") == []
    t = hlog.trailers(GOOD)
    assert t["Keywords"] == "Noise model, Physics & timing" and t["What"].startswith("a dephasing")
    # what GitHub puts below a description when it squashes does not hide the log
    assert hlog.trailers(GOOD + "\n---------\n\nCo-authored-by: Jane Roe <jane@example.com>\n") == t


@pytest.mark.parametrize("message,author,needle", [
    ("Subject only\n", "Jane Doe", "no 'Keywords:'"),
    (GOOD.replace("Why: Z-basis boards could not see dephasing\n", ""), "Jane Doe", "no 'Why:'"),
    (GOOD.replace("Noise model, Physics & timing", "Noisy stuff"), "Jane Doe", "not in qccd/history/keywords.txt"),
    (GOOD.replace("Noise model, Physics & timing", "Noise model, Studio, Rules, Docs"), "Jane Doe", "one to 3"),
    (GOOD.replace("What: a dephasing", "What: " + "x" * 300), "Jane Doe", "one short sentence"),
    (GOOD, "Claude", "add 'Contributor: <the person>'"),
    (GOOD.replace("Co-Authored-By", "Contributor: Codex\nCo-Authored-By"), "Jane Doe", "AI agent or a bot"),
    # its lines stand together: a Why in another paragraph is not part of it
    (GOOD.replace("\nWhat: a", "\n\nWhat: a"), "Jane Doe", "no 'What:'"),
])
def test_an_incomplete_log_is_refused(message, author, needle):
    assert any(needle in p for p in hlog.problems(message, author)), hlog.problems(message, author)


def test_a_sentence_github_wrapped_is_read_whole():
    """GitHub breaks a description's lines at 72 characters as it merges; the page showed half sentences."""
    log = hlog.log_of("""A change (#1)

Keywords: Noise model,
Machines
Why: A rate was read from the wrong table, so
two designs changed places: nobody saw it
What: The rate comes from the release, and a test
compares the two
Co-authored-by: Someone <a@b.c>

Generated with a tool""", "Jane Doe", hlog.load_keywords())
    assert log == {"keywords": ["Noise model", "Machines"], "contributor": "Jane Doe",
                   "why": "A rate was read from the wrong table, so two designs changed places: nobody saw it",
                   "what": "The rate comes from the release, and a test compares the two"}


def test_an_agent_author_names_its_person():
    msg = GOOD.replace("Co-Authored-By", "Contributor: Jane Doe\nCo-Authored-By")
    assert hlog.problems(msg, "claude[bot]") == []
    assert hlog.log_of(msg, "claude[bot]", hlog.load_keywords())["contributor"] == "Jane Doe"


def test_a_joint_contribution_names_every_person_and_is_found_under_each():
    """The user, 2026-12-16 ("joint contribution"): one update by two people is listed under each of them."""
    msg = GOOD.replace("Co-Authored-By", "Contributor: Yuewen Hou, johnye\nCo-Authored-By")
    assert hlog.problems(msg, "claude[bot]") == []
    e = hlog.log_of(msg, "claude[bot]", hlog.load_keywords())
    assert e["contributor"] == "Yuewen Hou, John Ye" and hlog.contributors(e["contributor"]) == ["Yuewen Hou", "John Ye"]
    assert hlog.contributors("Jane Doe and John Roe") == ["Jane Doe", "John Roe"] == hlog.contributors("Jane Doe & John Roe")
    assert hlog.contributors("Alexander Brand") == ["Alexander Brand"]
    assert any("AI agent" in x for x in hlog.problems(msg.replace("johnye", "Claude"), "Jane Doe"))
    PAGE = "<html><head><title>{title}</title><style>{style}{extra_css}</style></head><body><main>{body}</main></body></html>"
    entries = [{"commit": "a" * 40, "time": "2026-12-16T10:00:00+00:00", "subject": "s", "source": "msg", **e},
               {"commit": "b" * 40, "time": "2026-12-16T09:00:00+00:00", "subject": "s", "source": "msg",
                **{**e, "contributor": "John Ye"}}]
    page = hpage.page(PAGE, "", "https://github.com/x/y", entries)
    assert 'data-c="Yuewen Hou|John Ye"' in page and "Yuewen Hou, John Ye</span>" in page
    assert ">John Ye (2)</option>" in page and ">Yuewen Hou (1)</option>" in page


def test_keywords_are_matched_whatever_their_case():
    msg = GOOD.replace("Noise model, Physics & timing", "noise MODEL")
    assert hlog.log_of(msg, "Jane", hlog.load_keywords())["keywords"] == ["Noise model"]


def check_pr(monkeypatch, body, author="janedoe", title="A change"):
    for k, v in {"PR_TITLE": title, "PR_BODY": body, "PR_AUTHOR": author}.items():
        monkeypatch.setenv(k, v)
    return hlog.main(["check-pr"])


def test_a_pull_request_is_refused_without_its_log(monkeypatch, capsys):
    log = "Keywords: Docs\r\nWhy: to test the check\r\nWhat: a description with its log"
    assert check_pr(monkeypatch, "What it does.\r\n\r\n" + log) == 0
    assert check_pr(monkeypatch, log + "\r\n\r\nMade with an agent.") == 0
    capsys.readouterr()
    assert check_pr(monkeypatch, "What it does.") == 1
    assert "no 'Keywords:'" in capsys.readouterr().out
    assert check_pr(monkeypatch, "") == 1
    # an AI agent opening one in its own name must say who it worked for
    assert check_pr(monkeypatch, log, author="claude[bot]") == 1
    assert check_pr(monkeypatch, log + "\r\nContributor: Jane Doe", author="claude[bot]") == 0


def test_a_branch_is_not_history_until_it_is_merged(tmp_path):
    """Only what is on `main` is listed and checked: a branch's commits are squashed."""
    up, repo = tmp_path / "up", tmp_path / "r"
    g = lambda where, *a: subprocess.run(["git", "-C", str(where), "-c", "user.name=Jane Doe", "-c",
                                          "user.email=jane@example.com", *a], capture_output=True, text=True, check=True)
    up.mkdir()
    g(up, "init", "-q", "-b", "main")
    g(up, "commit", "-q", "--allow-empty", "-m", "On main\n\nKeywords: Docs\nWhy: a reason\nWhat: a change")
    g(tmp_path, "clone", "-q", str(up), str(repo))
    g(repo, "switch", "-q", "-c", "work")
    g(repo, "commit", "-q", "--allow-empty", "-m", "wip")
    assert [e["subject"] for e in hlog.history(repo=repo)] == ["On main"]


@pytest.fixture(scope="module")
def updates():
    return hlog.history()


@pytest.mark.history
def test_every_commit_after_the_rule_carries_its_log():
    assert hlog.check_history() == []


@pytest.mark.history
def test_every_commit_has_a_log_none_left_to_the_fallback(updates):
    auto = [e["commit"][:10] + " " + e["subject"][:50] for e in updates if e["source"] == "auto"]
    assert not auto, f"{len(auto)} commits without a log; add them to qccd/history/backfill.jsonl: {auto[:5]}"


def test_the_backfill_is_short_known_and_names_no_agent():
    known = hlog.load_keywords()
    for h, b in hlog.load_backfill().items():
        assert re.fullmatch(r"[0-9a-f]{40}", h)
        assert 1 <= len(b["keywords"]) <= hlog.MAX_KEYWORDS and set(b["keywords"]) <= set(known), h
        for f in ("why", "what"):
            assert 0 < len(b[f]) <= hlog.MAX_TEXT, (h, f)
            # no e-mail address and no IP address (an agent named as a FEATURE, "Codex starts by itself", is fine)
            assert not re.search(r"[\w.%+-]+@[\w-]+\.[a-z]{2,}|\b\d{1,3}(\.\d{1,3}){3}\b", b[f], re.I), (h, b[f])


@pytest.mark.history
def test_no_contributor_is_an_agent(updates):
    assert not [e for e in updates if hlog.is_agent(e["contributor"])]


@pytest.mark.history
def test_the_page_lists_every_update_and_its_keywords(updates):
    PAGE = "<html><head><title>{title}</title><style>{style}{extra_css}</style></head><body><main>{body}</main></body></html>"
    page = hpage.page(PAGE, "", "https://github.com/x/y", updates)
    assert page.count('class="hist-u"') == len(updates)
    assert 'data-k="Noise model"' in page and "#k=Noise%20model" in page
    assert not re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", page.split("<script>")[0])     # no e-mail address
    data = json.loads(hpage.data(updates))
    assert {d["commit"] for d in data} == {e["commit"] for e in updates}


@pytest.mark.history
def test_the_noise_model_strand_is_there(updates):
    """The user's example: every change made to the noise model is found under one keyword."""
    assert sum("Noise model" in e["keywords"] for e in updates) >= 10


def test_the_page_is_for_members():
    assert access.guard_of("history/") == "member"
    link = next(l for l in comments_api.MEMBER_LINKS if l["href"] == "/history/")
    # a place of the bar a member sees, not a line hidden in a menu; and the place it goes before exists
    assert link["bar"] == "people" and "menu" not in link
    assert 'data-part="people"' in (ROOT / "qccd" / "site" / "shell" / "nav.html").read_text(encoding="utf-8")


def test_the_rule_is_written_for_every_agent():
    text = (ROOT / "CLAUDE.md").read_text(encoding="utf-8")
    assert "## Update log" in text and "qccd/history/keywords.txt" in text and "never an AI agent" in text
