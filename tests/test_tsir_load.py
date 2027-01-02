"""`TSIR.load` reads a programme's file one instruction at a time, and reads what `json` reads."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from qccd.api import Machine
from qccd.compile import build
from qccd.ir.tsir import TSIR


@pytest.fixture(scope="module")
def doc() -> dict:
    d = build(Machine.ring(8, 2, 8).arch, "walk", 4).to_json()
    d["meta"]["note"] = 'the words "instructions": [ in a text, a \\ and a ⟩'
    return d


def _load(tmp_path: Path, text: str) -> TSIR:
    (tmp_path / "p.tsir.json").write_text(text, encoding="utf-8")
    return TSIR.load(tmp_path / "p.tsir.json")


@pytest.mark.parametrize("how", [{}, {"indent": 2}, {"separators": (",", ":")}, {"sort_keys": True}, {"ensure_ascii": False}], ids=str)
def test_a_file_is_read_however_it_is_written(doc, tmp_path, how):
    prog = _load(tmp_path, "\n " + json.dumps(doc, **how) + " \n")
    assert prog == TSIR.from_json(doc) and len(prog) == 6 and prog.meta == doc["meta"]


def test_a_programme_with_no_instructions_is_one(doc, tmp_path):
    assert len(_load(tmp_path, json.dumps({**doc, "instructions": []}))) == 0
    assert len(_load(tmp_path, json.dumps({k: v for k, v in doc.items() if k != "instructions"}))) == 0


def test_a_name_is_held_once(doc, tmp_path):
    prog = _load(tmp_path, json.dumps(doc))
    names = [p.ion for i in prog for p in i.participants]
    assert len(names) > len(set(names)) == len({id(n) for n in names})


@pytest.mark.parametrize("spoil", [
    lambda t: t[:-1], lambda t: t + "x", lambda t: t[:-1] + ",}", lambda t: t.replace("}], ", "},], ", 1),
    lambda t: t.replace('"instructions": [', '"instructions": [[', 1), lambda t: "", lambda t: t.replace(": ", " ", 1),
], ids=["cut short", "two documents", "a comma at the end", "a comma in the list", "a bracket too many", "empty", "no colon"])
def test_a_spoiled_file_gives_jsons_own_error(doc, tmp_path, spoil):
    text = spoil(json.dumps({"instructions": doc["instructions"], **doc}))
    with pytest.raises(json.JSONDecodeError) as want:
        json.loads(text)
    with pytest.raises(json.JSONDecodeError) as got:
        _load(tmp_path, text)
    assert str(got.value) == str(want.value)
