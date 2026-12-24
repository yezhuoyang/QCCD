"""The Distributed Computation page: a leaderboard for each circuit, grouped by algorithm."""
from __future__ import annotations

import html
import json
import random
import re
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

from qccd.distributed.ir.check import read_qasm
from qccd.site import distributed_boards as boards

HEAD = 'OPENQASM 2.0;\ninclude "qelib1.inc";\n'


def circuit(n, gates) -> str:
    return HEAD + f"qreg q[{n}];\n" + "\n".join(
        f"{name}{f'({p})' if p else ''} {','.join(f'q[{q}]' for q in args)};" for name, p, args in gates)


def some_gates(rng, n, length):
    kinds = [("h", "", 1), ("t", "", 1), ("cx", "", 2), ("cx", "", 2), ("cz", "", 2), ("rzz", "0.3", 2)]
    return [(name, p, tuple(rng.sample(range(n), k))) for name, p, k in (rng.choice(kinds) for _ in range(length))]


@pytest.mark.parametrize("seed", range(20))
def test_a_circuit_has_one_shape_whatever_its_qubits_are_called(seed):
    """Other names, and gates that share no qubit in another order: the same board.  Another circuit: another."""
    rng = random.Random(seed)
    n = rng.randint(2, 6)
    gates = some_gates(rng, n, 24)
    names = rng.sample(range(n + 2), n)
    other = [(g, p, tuple(names[q] for q in args)) for g, p, args in gates]
    for _ in range(200):
        i = rng.randrange(len(other) - 1)
        if not set(other[i][2]) & set(other[i + 1][2]):
            other[i], other[i + 1] = other[i + 1], other[i]
    shape = boards.shape(circuit(n, gates))
    assert boards.shape(circuit(n + 2, other)) == shape
    i = rng.randrange(len(gates))
    changed = [*gates[:i], *gates[i + 1:]]
    assert boards.shape(circuit(n, changed)) != shape
    first = next((i for i, g in enumerate(gates) if g[0] == "h"), None)
    if first is not None:
        assert boards.shape(circuit(n, [*gates[:first], ("t", "", gates[first][2]), *gates[first + 1:]])) != shape


def design(slug, units, ms=1.0, pairs=1, gates=(("h", "", (0,)), ("cx", "", (0, 1)))) -> boards.Design:
    return boards.Design(slug, slug.title(), boards.shape(circuit(2, gates)), 2, len(gates), 1, units,
                         dict(units=len(units), lanes=2, zones=30, pairs=pairs, ms=ms), 1, 3, 40, None)


@pytest.fixture
def one_board(monkeypatch):
    monkeypatch.setattr(boards, "FIELDS", (boards.Field("field", "A field", "About it.", (
        boards.Board("first", "A circuit", "what it does", ("d0",)),)),))


def test_a_circuit_needs_two_architectures_and_a_design_needs_a_board(one_board):
    a, same, b = design("d0", ["chain4", "race8"]), design("d1", ["race8", "chain4", "race8"], 0.5), design("d2", ["ring6d"], 2.0)
    with pytest.raises(ValueError, match="one architecture"):                       # more of the same units is not another one
        boards.assign({"d0": a, "d1": same})
    ranked = boards.assign({"d0": a, "d1": same, "d2": b})["first"]
    assert [d.slug for d, _ in ranked] == ["d1", "d0", "d2"]                        # the best time first
    with pytest.raises(ValueError, match="no board takes the circuit of d3"):
        boards.assign({"d0": a, "d2": b, "d3": design("d3", ["ring6d"], gates=[("h", "", (0,))])})
    with pytest.raises(ValueError, match="not built: d0"):
        boards.assign({"d2": b})


@pytest.mark.skipif(shutil.which("node") is None, reason="needs node")
def test_a_reader_ranks_a_board_and_opens_it_whole(one_board, tmp_path):
    designs = {f"d{i}": design(f"d{i}", [["chain4", "race8", "ring6d"][i % 3]], ms=1 + i / 4, pairs=20 - i) for i in range(9)}
    body = boards.index_body(designs, {"d3": "native-ghz"})
    from qccd.hamsim.site import CSS, RANK_JS
    page = tmp_path / "index.html"
    page.write_text(f"<!doctype html><meta charset=utf-8><style>{CSS}{boards.CSS}</style>{body}<script>{RANK_JS}{boards.JS}</script>", encoding="utf-8")
    r = subprocess.run(["node", str(Path(__file__).with_name("distributed_boards.mjs")), str(page)], capture_output=True, text=True,
                       encoding="utf-8", timeout=120)
    if r.returncode == 2:
        pytest.skip("needs Chrome")
    assert r.returncode == 0, r.stderr
    seen = json.loads(r.stdout)
    assert seen["opens"]["heads"] == ["#", "Design", "QCCDs", "Factory lanes", "Trap zones", "Bell pairs", "Pairs at once", "Factory attempts", "Time, ms"]
    assert seen["opens"]["rows"] == [[str(i + 1), f"D{i}", f"{1 + i / 4:.2f}"] for i in range(boards.SHORT)]
    assert seen["pairs"]["heads"] == ["#", "Design", "QCCDs", "Factory lanes", "Trap zones", "Time, ms", "Pairs at once", "Factory attempts", "Bell pairs"]
    best = [[str(k + 1), f"D{8 - k}", str(12 + k)] for k in range(9)]
    assert seen["pairs"]["rows"] == best[:boards.SHORT] == seen["short"]["rows"] and seen["all"]["rows"] == best
    assert seen["stays"] == "/#first" and seen["moves"] == "/guide.html#native-ghz"


def test_every_address_on_the_page_is_its_own():
    ids = [x for f in boards.FIELDS for x in (f.id, *(b.id for b in f.boards))]
    assert len(ids) == len(set(ids))
    assert {f.id for f in boards.FIELDS} >= {"hamiltonian-simulation", "grover"}
    entries = boards.index_entries()
    assert {e["u"] for e in entries} == {"distributed/", *(f"distributed/#{b.id}" for f in boards.FIELDS for b in f.boards)}
    assert not any("<" in e["t"] for e in entries)


# ---------------------------------------------------------------- the built section (tests/test_distributed.py calls this)

def acts(source: str, start: np.ndarray, n: int) -> np.ndarray:
    """A small circuit on a state of its own: nothing here is shared with the checkers of the site."""
    r, w = 2 ** -.5, np.exp(1j * np.pi / 4)
    one = dict(h=[[r, r], [r, -r]], x=[[0, 1], [1, 0]], t=[[1, 0], [0, w]], tdg=[[1, 0], [0, w.conjugate()]], s=[[1, 0], [0, 1j]])
    v = start.reshape((2,) * n)
    for g in read_qasm(source)[1]:
        if g.name in one:
            v = np.moveaxis(np.tensordot(np.array(one[g.name]), v, (1, g.args[0])), 0, g.args[0])
            continue
        assert g.name in ("cx", "cz"), g
        a, b = g.args
        at, v = [slice(None)] * n, v.copy()
        at[a] = 1
        if g.name == "cz":
            at[b] = 1
            v[tuple(at)] *= -1
        else:
            v[tuple(at)] = np.flip(v[tuple(at)], b - (b > a))
    return v.reshape(-1)


def check_index(index: str, pages: dict[str, str]) -> None:
    """The built page against the design pages it links to."""
    from qccd.hamsim.lang import ham as hamlang

    designs = {slug: boards.read(slug, page) for slug, page in pages.items()}
    source = lambda slug: "\n".join("".join(part for _, part in line) for layer in boards.record(pages[slug])["layers"]["layers"]
                                    if layer["id"] == "src" for line in layer["lines"])
    listed = []
    for field in boards.FIELDS:
        assert f'<a href="#{field.id}">' in index and f'<h2 id="{field.id}">' in index
        for b in field.boards:
            card = index.split(f'<div class="hs-inst" id="{b.id}">', 1)[1].split('<div class="hs-inst"', 1)[0]
            rows = [(re.search(r'href="designs/([^"/]+)/"', row)[1], row) for row in card.split("<tbody>", 1)[1].split("</tbody>")[0].split("</tr>")[:-1]]
            slugs = [s for s, _ in rows]
            listed += slugs
            assert len({frozenset(designs[s].units) for s in slugs}) >= 2, b.id     # every circuit on two architectures
            assert [designs[s].values["ms"] for s in slugs] == sorted(designs[s].values["ms"] for s in slugs)
            for slug, row in rows:
                record, cells = boards.record(pages[slug]), re.findall(r"<td[^>]*>([\d.,]+)</td>", row)
                run = record["notes"]["machine"]
                own = record["evaluation"]["values"]["T"]                       # the runtime in the page's header
                assert cells[1:] == [f"{len(run['modules']):,}", cells[2], f"{record['arch']['summary']['n_sites']:,}", f"{len(run['pairs']):,}",
                                     cells[5], str(designs[slug].at_once), cells[7], cells[5]], (slug, cells)
                assert abs(float(cells[5].replace(",", "")) - own) < .0101, (slug, cells, own)
                assert html.escape(record["headline"], quote=True) in row and not record["headline"].startswith("Circuit on")
            # designs with different circuits: the same state, or the same operation
            reps = [x if isinstance(x, str) else x[0] for x in b.designs]
            if len(reps) > 1:
                n = max(read_qasm(source(s))[0] for s in reps)
                starts = np.eye(2 ** n, dtype=complex)[:1 if b.same == "state" else None]
                first, *others = [np.array([acts(source(s), v, n) for v in starts]) for s in reps]
                assert all(np.allclose(first, o) for o in others), b.id
            if designs[slugs[0]].ham:
                assert hamlang.to_html("H") in card and "Trotter" not in card
    assert sorted(listed) == sorted(pages)                                          # every design, once
