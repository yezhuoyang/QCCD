# Designs

A short text, accepted before the code, for a change that affects every published result or every user: noise and physics numbers, what a rule means, file formats, the public Python interface, the `qccd` command, leaderboard scoring.

1. Copy the template below to `docs/design/<short-name>.md` and open a pull request that holds only the design.
2. Discuss it there. It is accepted when an owner of each part it touches approves, and merged then.
3. The code follows in its own pull requests, which link to the design.

```markdown
# <What will be different, in one line>

**Author:** <a person>   **Status:** proposed | accepted | replaced by <design>

## Problem
What cannot be done today, or is wrong. With an example.

## Change
What a user sees: the new numbers, syntax, call or file, each with its source.

## What it does to published results
Which boards, studies and pages change, and how old results stay reproducible.

## Alternatives
What else was considered, and why not.
```
