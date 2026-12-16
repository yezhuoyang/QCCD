"""`python -m qccd.crypto show`    the leaderboards, as text
`python -m qccd.crypto page OUT.html`    the section's index alone, without the site's bar (to look at)
"""
from __future__ import annotations

import argparse
import sys

from . import catalogue as cg


def _show() -> None:
    cat = cg.catalogue()
    for s in cat["schemes"]:
        print(f"\n== {s.title}: {s.problem}" + ("  (future)" if s.future else ""))
        for k in (k for k in cat["keys"] if k.scheme == s.id):
            print(f"\n  {k.title}")
            for r in sorted((r for r in cat["rows"] if r.key == k.id),
                            key=lambda r: (r.number("t_break") is None, (r.number("t_break") or r).value if r.number("t_break") else 0)):
                t, q = r.number("t_break"), r.number("ions")
                print(f"    [{r.kind:9}] {r.title[:62]:62} {(t.shown if t else '—'):>14} {(q.shown if q else '—'):>18}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m qccd.crypto", description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("show")
    pg = sub.add_parser("page")
    pg.add_argument("out")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    if a.cmd == "show":
        _show()
    else:
        from . import site
        site.standalone_index(a.out)
        print(a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
