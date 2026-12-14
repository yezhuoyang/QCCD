# Rules for coding agents in this repository

## Design pages: one template, no overlays

Every page that shows a programme on a machine (a board entry, a Goal point, an RSA-2048
program, a gadget, an official entry, a book or compilation example, the workspace studio) is
written by `qccd.viz.render.render_html` and by nothing else.

- **Never patch a page after `render_html` writes it.** No CSS or JS that restyles,
  rearranges or hides the template's own elements (the Program column, the listings, the
  stage card, the transport bar, the rail). A feature a page needs is a parameter of
  `render_html` (as `notes=`, `ruleset=`, `open_pane=` are) or part of the template for
  every page.
- **Always say `source=`.** Pass the circuit's source map (`qccd.ir.source_map.build(prog,
  cert, qasm)`) whenever the programme was compiled from a circuit: it gives the Program
  column its Hardware / Gates / Both views. Write `source=None` only when no circuit stands
  behind the programme.
- **Don't copy another generator's page code.** Call `render_html` with the parameters you
  need. If something is missing, add it to the template so every page gets it.
- **Delete what you replace.** When a feature moves into the template, remove the old code
  path in the same change.

`tests/test_one_template.py` enforces this. It fails on a `render_html` call without
`source=`, on a file outside the template that names the template's layout elements (apart
from a short, shrinking list of add-ons), and on the return of the removed overlay's names.

Editing `qccd/viz/render.py` or the JS it inlines changes the page stamp, so every built page
must be rebuilt (see `tests/test_board_engine.py`).

## Update log: every commit, written for people

Every commit ends with a short update log, the last paragraph of its message, next to any
`Co-Authored-By` line. The website's Update History page (`history/`) lists them, so that, for
example, every change ever made to the noise model can be found under one keyword.

```
Keywords: Noise model, Physics & timing
Why: Price what a schedule does, not only its gates, with cited numbers and channels stim can sample
What: Adds qccd-noise@2 (idle and transport dephasing, n-bar floor, readout crosstalk, reset error)
```

(the log of 1e409b25, written afterwards). Field by field:

- **Keywords**: one to three from `qccd/history/keywords.txt`, spelled as there. A new keyword
  is allowed: add its line to that file in the same commit.
- **Why** and **What**: one short sentence each (200 characters at most), for a reader who
  doesn't know the code. Why is the motivation: the problem, who asked, the goal. What is the
  change, not the files.
- **Contributor**: the person, never an AI agent. The commit's author is used, so an agent
  committing under the user's git name writes nothing. Write `Contributor: <name>` only when the
  author is not the person (an agent's own identity, a bot, a commit made for someone else).
- **Time** is the commit's author date.

The `commit-msg` hook (`.githooks/commit-msg`, on with `git config core.hooksPath .githooks`)
refuses a commit without a valid log. `python qccd/history/log.py check` (run by CI on every
push) fails on any commit made after the rule that has no log. A commit already pushed without
one gets a line in `qccd/history/backfill.jsonl` instead (`"late": true`). Merge commits, and
`fixup!`/`squash!` commits, need none.
