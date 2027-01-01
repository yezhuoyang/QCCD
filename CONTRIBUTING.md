# Contributing to QCCD Studio

Thank you for helping. People and coding agents follow the same path; the last section says what is asked of agents.

## Set up

```bash
git clone https://github.com/QCCDStudio/qccdstudio.git && cd qccdstudio
python3 -m venv .venv && source .venv/bin/activate    # Windows: py -m venv .venv; .venv\Scripts\activate
pip install -e ".[agent,official,site]" pytest pytest-timeout ruff import-linter
qccd toolchain install                                 # the compiler and the Lean checker, prebuilt
```

Python 3.10 or newer. Node.js and Chrome are needed for the browser tests only.

## Make a change

1. **Small or obvious:** open a pull request. **Larger:** open an issue first, so that nobody writes something that cannot be merged.
2. **Start from `main`**, on a branch of your own or a fork. Nobody pushes to `main`.
3. **One change in one pull request.** A move or a rename is never mixed with an edit.
4. **Add a test** that fails without your change.
5. **Delete what you replace**, in the same pull request.
6. **Write the description for a reader who doesn't know the code**, ending with the update log (below).

### Which part may use which

The package is a stack of layers, and a part may import only from its own layer and the ones below. So a machine description never depends on the website, and each part can be used and tested without what is above it. The order is at the end of [`pyproject.toml`](pyproject.toml).

`ignored_imports` there lists the imports that still break the order. Take lines out when you can, and never add one. If you need something from a higher layer, move the shared code down.

### Write a design first

Some changes affect every published result or every user. Write a short design in [`docs/design/`](docs/design/README.md) and have it accepted before the code:

- noise or physics numbers, and what a hardware rule means
- file formats: architectures, programs, certificates, rule and evaluation languages
- the public Python interface and the `qccd` command
- how a leaderboard scores or ranks

A published model is never edited. A change to `qccd-noise@9` is `qccd-noise@10`.

## Test

```bash
python -m pytest $(python tools/ci/shard.py quick) -q   # a few minutes, needs nothing but Python
python -m pytest tests/test_rules.py -q                 # the file about what you changed
ruff check
lint-imports                                            # which part of the package may use which
```

All tests take over half an hour on one computer. GitHub runs them in parts on your pull request in about twenty-five minutes, so there is no need to run them all yourself. It also builds the whole website.

To see a page of the website you changed, build its section: `python -m qccd site --list` names them, and `python -m qccd site --only home` writes one into `site/`.

A test that needs something extra says so with a marker (`history`, `node`, `browser`, `compiler`, `checker`, `lean`, `extras`, `cert`, `deck`; see [`tests/conftest.py`](tests/conftest.py)) and is skipped where that is missing. When your computer has it all, `--require node,browser,compiler` makes sure nothing is skipped silently.

A known fault is an issue, and its test is `xfail(strict=True)` with the issue's number. A test is never switched off without one.

## The update log

The description ends with three lines, shown on the website's [Update History](https://qccd.academy/history/):

```
Keywords: Noise model, Physics & timing
Why: <the motivation, one short sentence>
What: <what changed, one short sentence>
```

The keywords are in [`qccd/history/keywords.txt`](qccd/history/keywords.txt). [CLAUDE.md](CLAUDE.md#update-log-every-pull-request-written-for-people) has the details.

## Review and merge

Two checks must pass, `ci-ok` and `update-log`, and an owner of the code you changed must approve ([CODEOWNERS](.github/CODEOWNERS)). The pull request is then merged as one commit whose message is its description.

Merging does not change qccd.academy. A maintainer puts a new version online.

**To become an owner** of a part you know well, say so in an issue after a few merged pull requests. Review is what limits this project's speed, so owners are welcome.

## Leaderboard entries

A design for the leaderboard needs no pull request: `qccd submit --local --board <title>` checks it on your computer, and `qccd publish` sends it. See [docs/workspace.md](docs/workspace.md).

## Coding agents

- Read [AGENTS.md](AGENTS.md) first.
- A named person is responsible for every agent's pull request: they have read it and can answer for it. The description says that an agent was used.
- Work within what that person asked for. Report anything else you find as an issue.
- An agent never approves or merges a pull request.
- Say what you ran and what it said. A check you did not run is named as not run.

## Licence

Contributions are under the [Apache License 2.0](LICENSE). Code or data by others needs its licence beside it and a line in [NOTICE](NOTICE). Take part as the [code of conduct](CODE_OF_CONDUCT.md) asks.
