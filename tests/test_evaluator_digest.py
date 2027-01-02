"""A report names the evaluator that wrote it by a digest of its files: none may be left out."""

from __future__ import annotations

import ast
from pathlib import Path

from qccd import workspace

PACKAGE = Path(workspace.__file__).resolve().parents[1]


def _module(name: str) -> Path | None:
    p = PACKAGE.parent.joinpath(*name.split("."))
    return next((f for f in (p / "__init__.py", p.with_suffix(".py")) if f.is_file()), None)


def _imports(f: Path) -> set[Path]:
    """The package's modules `f` imports, also inside a function, each with the packages above it."""
    here, names = f.relative_to(PACKAGE.parent).parts[:-1], []
    for n in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
        if isinstance(n, ast.ImportFrom):
            base = ".".join([*here[:len(here) - n.level + 1], *filter(None, [n.module])]) if n.level else n.module
            names += [base, *(f"{base}.{a.name}" for a in n.names)]
        elif isinstance(n, ast.Import):
            names += [a.name for a in n.names]
    parts = [n.split(".") for n in names if n.startswith("qccd.")]
    return {m for p in parts for i in range(2, len(p) + 1) if (m := _module(".".join(p[:i])))}


def test_the_digest_covers_every_module_the_evaluator_reaches():
    covered, start = set(workspace._source_files()), PACKAGE / "workspace" / "evaluator.py"
    seen, todo = {start}, [start]
    while todo:
        new = _imports(todo.pop()) - seen - {PACKAGE / "workspace" / "__init__.py"}      # this digest's own file
        seen |= new
        todo += new
    assert len(seen) > 50
    assert not sorted(f.relative_to(PACKAGE).as_posix() for f in seen - covered)


def test_the_digest_covers_the_rules_and_metrics_as_well_as_the_code():
    names = {f.relative_to(PACKAGE).as_posix() for f in workspace._source_files()}
    for folder, kind in (("ruleset/library", ".rules"), ("evalset/library", ".eval"), ("phys/presets", ".json")):
        assert [n for n in names if n.startswith(folder) and n.endswith(kind)], folder
    assert not [n for n in names if n.endswith(".pyc")]


def test_a_changed_rule_set_is_a_different_evaluator(tmp_path, monkeypatch):
    for name, text in (("ruleset/a.rules", "one"), ("verify/b.py", "two")):
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_text(text, encoding="utf-8")
    monkeypatch.setattr(workspace, "_PKG", tmp_path)
    before = workspace.evaluator_identity()["source_digest"]
    (tmp_path / "ruleset/a.rules").write_text("another", encoding="utf-8")
    assert workspace.evaluator_identity()["source_digest"] != before
