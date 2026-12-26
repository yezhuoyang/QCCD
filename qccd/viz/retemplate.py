"""Give pages that are already built the current template, without rendering them again.

    python -m qccd.viz.retemplate PATH [PATH ...]        rewrite the stale pages under each PATH
    python -m qccd.viz.retemplate --check PATH [...]     write nothing; exit 1 if any page is stale

A change to the template or to a script it inlines moves the page stamp (`render.page_stamp`), and
every page built before it is stale.  Rendering them again means compiling and replaying every
programme, which is hours for a board of large machines.  But a page is the template around its
own title and ONE block of data, and a template change touches neither: `render.retemplate` fills
the current template with what the page already holds, byte for byte what `render_html` would
write.  This module does that to files and folders.

A PATH is a page or a folder (searched through all its folders).  A file that is not a page
`render_html` wrote is left alone, and so is a page the website has wrapped (its bar, the Debug
loader): wrap the re-templated page again instead.  A folder's `manifest*.json`, where it lists
its pages with their size (`"page"`, `"bytes"`), gets the new sizes.

What this cannot do is notice that the DATA would be different today (a change to
`build_view_model`, or to the compiler behind the programme): such pages must be rendered again,
by the script that built them.  Pages come out with LF line ends, as `render_html` writes them.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import render


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8", newline="")


def retemplate_file(p: Path, write: bool = True) -> str:
    """One file: "fresh" (already current), "done" (rewritten, or would be), "other" (not a page
    `render_html` wrote), "wrapped" (the website's copy) or "old" (its data cannot be read)."""
    text = _read(p)
    if not render._PAGE_STAMP.search(text):
        return "other"
    if any(mark in text for mark in render._WRAPPERS):
        return "wrapped"
    try:
        new = render.retemplate(text)
    except ValueError:
        return "old"
    if new == text.replace("\r\n", "\n"):
        return "fresh"
    if write:
        p.write_text(new, encoding="utf-8", newline="")
    return "done"


def _manifests(folder: Path, changed: set[str], write: bool) -> list[str]:
    """The folder's manifests with the sizes of the pages that changed; the problems, if any."""
    problems = []
    for m in sorted(folder.glob("manifest*.json")):
        raw = _read(m)
        nl = "\r\n" if "\r\n" in raw else "\n"
        text = raw.replace("\r\n", "\n")
        try:
            rows = json.loads(text)
        except ValueError:
            continue
        if not isinstance(rows, list):
            continue
        mine = [r for r in rows if isinstance(r, dict) and r.get("page") in changed and "bytes" in r]
        if not mine:
            continue
        tail = "\n" if text.endswith("\n") else ""
        if json.dumps(rows, indent=1) + tail != text:
            problems.append(f"{m}: not written the way this tool writes a manifest; its page sizes are stale")
            continue
        for r in mine:
            r["bytes"] = len(_read(folder / r["page"]).replace("\r\n", "\n").encode("utf-8")) if write else r["bytes"]
        if write:
            m.write_text((json.dumps(rows, indent=1) + tail).replace("\n", nl), encoding="utf-8", newline="")
    return problems


def retemplate_paths(paths, write: bool = True) -> dict:
    """Every page under `paths`: {"fresh": [...], "done": [...], "wrapped": [...], "old": [...],
    "other": n, "problems": [...]}, the lists holding paths."""
    out = {"fresh": [], "done": [], "wrapped": [], "old": [], "other": 0, "problems": []}
    by_folder: dict[Path, set[str]] = {}
    for root in map(Path, paths):
        if not root.exists():
            out["problems"].append(f"{root}: no such file or folder")
            continue
        for p in ([root] if root.is_file() else sorted(root.rglob("*.html"))):
            kind = retemplate_file(p, write)
            if kind == "other":
                out["other"] += 1
                continue
            out[kind].append(str(p))
            if kind == "done":
                by_folder.setdefault(p.parent, set()).add(p.name)
    for folder, changed in sorted(by_folder.items()):
        out["problems"] += _manifests(folder, changed, write)
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in argv
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print(__doc__.strip().split("\n\n")[0] + "\n\n" + "\n".join(__doc__.strip().split("\n")[2:4]))
        return 2
    r = retemplate_paths(paths, write=not check)
    print(f"page stamp {render.page_stamp()}: {len(r['done'])} page(s) {'stale' if check else 're-templated'}, "
          f"{len(r['fresh'])} already current, {len(r['wrapped'])} wrapped by the website (left), "
          f"{len(r['old'])} too old to read (render them again), {r['other']} other file(s)")
    for key, word in (("old", "too old"), ("wrapped", "wrapped")):
        for p in r[key][:20]:
            print(f"  {word}: {p}")
    for line in r["problems"]:
        print(f"  problem: {line}")
    return 1 if r["old"] or r["problems"] or (check and r["done"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
