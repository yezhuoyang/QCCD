"""Give pages that are already built the current template, without rendering them again.

    python -m qccd.viz.retemplate PATH [PATH ...]        rewrite the stale pages under each PATH
    python -m qccd.viz.retemplate --check PATH [...]     write nothing; exit 1 if any page is stale
    python -m qccd.viz.retemplate --jobs=N PATH [...]    N pages at a time (8 unless said)
    python -m qccd.viz.retemplate --all PATH [...]       also the pages a folder's manifest does not list

A change to the template or to a script it inlines moves the page stamp (`render.page_stamp`), and
every page built before it is stale.  Rendering them again means compiling and replaying every
programme, which is hours for a board of large machines.  But a page is the template around its
own title and ONE block of data, and a template change touches neither: `render.retemplate` fills
the current template with what the page already holds, byte for byte what `render_html` would
write.  This module does that to files and folders.

A PATH is a page or a folder (searched through all its folders).  A file that is not a page
`render_html` wrote is left alone, and so is a page the website has wrapped (its bar, the Debug
loader): wrap the re-templated page again instead.  A folder's `manifest*.json`, where it lists
its pages with their size (`"page"`, `"bytes"`), gets the sizes of the pages as they are now.  In
such a folder the manifest says which pages are the folder's: a page it does not list (an entry
of an earlier ranking, left behind) is not touched unless `--all` is given.

What this cannot do is notice that the DATA would be different today (a change to
`build_view_model`, or to the compiler behind the programme): such pages must be rendered again,
by the script that built them.  Pages come out with LF line ends, as `render_html` writes them.
"""
from __future__ import annotations

import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import render

#: pages worked on at a time.  The work itself is light; what takes the time on a busy machine is
#: the first opening of each file (a virus scanner reads it before the program may), and those
#: waits pass side by side.
JOBS = 8


def _read(p: Path) -> str:
    with p.open(encoding="utf-8", newline="") as f:      # read_text(newline=) needs Python 3.13
        return f.read()


def retemplate_file(p: Path, write: bool = True) -> tuple[str, int]:
    """One file: what it was, and the size of the page as `render_html` writes it (0 where it is
    not a current page now).  "fresh" (already current), "done" (rewritten, or would be), "other"
    (not a page `render_html` wrote), "wrapped" (the website's copy) or "old" (its data cannot be
    read)."""
    text = _read(p)
    if not render._PAGE_STAMP.search(text):
        return "other", 0
    if any(mark in text for mark in render._WRAPPERS):
        return "wrapped", 0
    try:
        new = render.retemplate(text)
    except ValueError:
        return "old", 0
    if new == text.replace("\r\n", "\n"):
        return "fresh", len(new.encode("utf-8"))
    if write:
        p.write_text(new, encoding="utf-8", newline="")
    return "done", len(new.encode("utf-8"))


def _manifests(folder: Path, sizes: dict[str, int], write: bool) -> tuple[list[str], list[str]]:
    """The folder's manifests with the sizes of its current pages, where a size is not the page's
    (a page just rewritten, or one a run that was cut short rewrote): the manifests that had such
    sizes, and the problems, if any."""
    problems, behind = [], []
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
        mine = [r for r in rows if isinstance(r, dict) and r.get("page") in sizes and "bytes" in r
                and r["bytes"] != sizes[r["page"]]]
        if not mine:
            continue
        tail = "\n" if text.endswith("\n") else ""
        if json.dumps(rows, indent=1) + tail != text:
            problems.append(f"{m}: not written the way this tool writes a manifest; its page sizes are stale")
            continue
        behind.append(str(m))
        for r in mine:
            r["bytes"] = sizes[r["page"]]
        if write:
            m.write_text((json.dumps(rows, indent=1) + tail).replace("\n", nl), encoding="utf-8", newline="")
    return behind, problems


def _listed(folder: Path) -> set[str] | None:
    """The pages the folder's manifests list, or None where no manifest lists any."""
    names: set[str] = set()
    for m in folder.glob("manifest*.json"):
        try:
            rows = json.loads(_read(m))
        except ValueError:
            continue
        if isinstance(rows, list):
            names |= {r["page"] for r in rows if isinstance(r, dict) and isinstance(r.get("page"), str)}
    return names or None


def retemplate_paths(paths, write: bool = True, jobs: int = JOBS, every: bool = False) -> dict:
    """Every page under `paths`: {"fresh": [...], "done": [...], "wrapped": [...], "old": [...],
    "manifests": [...], "unlisted": [...], "other": n, "problems": [...]}, the lists holding paths
    ("manifests": those whose sizes were behind their pages; "unlisted": pages left alone because
    their folder's manifest does not list them, unless `every`).  `jobs` pages at a time."""
    out = {"fresh": [], "done": [], "wrapped": [], "old": [], "manifests": [], "unlisted": [], "other": 0,
           "problems": []}
    files: list[Path] = []
    listed: dict[Path, set[str] | None] = {}
    for root in map(Path, paths):
        if not root.exists():
            out["problems"].append(f"{root}: no such file or folder")
            continue
        if root.is_file():
            files.append(root)                           # a page named by itself is always taken
            continue
        for p in sorted(root.rglob("*.html")):
            if p.parent not in listed:
                listed[p.parent] = None if every else _listed(p.parent)
            if listed[p.parent] is not None and p.name not in listed[p.parent]:
                out["unlisted"].append(str(p))
            else:
                files.append(p)
    files = list(dict.fromkeys(files))
    with ThreadPoolExecutor(max_workers=max(1, jobs)) as pool:
        results = list(pool.map(lambda p: retemplate_file(p, write), files))
    by_folder: dict[Path, dict[str, int]] = {}
    for p, (kind, size) in zip(files, results):
        if kind == "other":
            out["other"] += 1
            continue
        out[kind].append(str(p))
        if kind in ("done", "fresh"):
            by_folder.setdefault(p.parent, {})[p.name] = size
    for folder, sizes in sorted(by_folder.items()):
        behind, problems = _manifests(folder, sizes, write)
        out["manifests"] += behind
        out["problems"] += problems
    return out


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    check = "--check" in argv
    jobs = next((int(a.split("=", 1)[1]) for a in argv if a.startswith("--jobs=")), JOBS)
    paths = [a for a in argv if not a.startswith("--")]
    if not paths:
        print("\n".join(__doc__.strip().split("\n")[:5]))
        return 2
    r = retemplate_paths(paths, write=not check, jobs=jobs, every="--all" in argv)
    behind = "behind their pages" if check else "given their pages' sizes"
    print(f"page stamp {render.page_stamp()}: {len(r['done'])} page(s) {'stale' if check else 're-templated'}, "
          f"{len(r['fresh'])} already current, {len(r['wrapped'])} wrapped by the website (left), "
          f"{len(r['old'])} too old to read (render them again), {r['other']} other file(s); "
          f"{len(r['manifests'])} manifest(s) {behind}; {len(r['unlisted'])} file(s) left that their "
          f"folder's manifest does not list")
    for key, word in (("old", "too old"), ("wrapped", "wrapped")):
        for p in r[key][:20]:
            print(f"  {word}: {p}")
    for line in r["problems"]:
        print(f"  problem: {line}")
    return 1 if r["old"] or r["problems"] or (check and (r["done"] or r["manifests"])) else 0


if __name__ == "__main__":
    raise SystemExit(main())
