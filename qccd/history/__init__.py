"""The update history: every commit's short log (keywords, why, what, when, who).

`log.py` holds the rule, the hook's check and the history; `keywords.txt` the vocabulary;
`backfill.jsonl` the logs written afterwards for commits from before the rule.
"""

from .log import check_history, history, load_keywords, problems, trailers

__all__ = ["check_history", "history", "load_keywords", "problems", "trailers"]
