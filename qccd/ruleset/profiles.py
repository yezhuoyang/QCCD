"""How the rules are shown: in groups (`groups.json`), and architecture by architecture
(`profiles.json`, whose rules' words come from the executable catalogue)."""

from __future__ import annotations

import json
from pathlib import Path

from . import catalogue, load

_HERE = Path(__file__).resolve().parent


def rule_groups() -> list[dict]:
    """The groups, in the order shown: each has an id, a title, a sentence and its rules' ids."""
    return json.loads((_HERE / "groups.json").read_text(encoding="utf-8"))


def architecture_profiles() -> list[dict]:
    """Return website profiles whose rule prose comes from the checker itself."""
    profiles = json.loads((_HERE / "profiles.json").read_text(encoding="utf-8"))
    rules = {rule.id: rule for rule in catalogue().rules}
    for profile in profiles:
        selected = load(profile["ruleset"])
        unknown = set(profile["rule_ids"]) - set(selected.ids)
        if unknown:
            raise ValueError(
                f"architecture profile {profile['id']!r} names rules outside "
                f"{selected.name!r}: {', '.join(sorted(unknown))}")
        profile["ruleset_title"] = selected.title
        profile["rules"] = [
            {"id": rid, "title": rules[rid].title, "statement": rules[rid].about}
            for rid in profile["rule_ids"]
        ]
    return profiles


def page_data() -> str:
    """Both, as the script a page holds before `qccd/workspace/web/rules.js`, which shows them."""
    text = (f"window.QCCD_RULE_GROUPS={json.dumps(rule_groups())};"
            f"window.QCCD_RULE_PROFILES={json.dumps(architecture_profiles())};")
    return "<script>" + text.replace("</", "<\\/") + "</script>"
