"""The four layers of a Hamiltonian simulation as programs (qccd/hamsim/lang, docs/hamsim-languages.md).

A Hamiltonian (.ham), a logical circuit (.lq) and a code's protocols (.qec) are texts; each is
read, checked against the layer above, and lowered to the layer below.  These tests hold the
published programs to every check, and hold the checks to refusing the wrong program AT ITS
LINE: a checker that passes everything is the failure this file exists to catch.  Then the two
places the layers are shown: `render_html(layers=...)` and the section's pages.  Seconds.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from qccd.hamsim import catalogue as cg, syndrome
from qccd.site import hamsim as site
from qccd.hamsim.lang import compile as comp
from qccd.hamsim.lang import ham, logical, qec, stack, web
from qccd.hamsim.lang.lex import LangError, show

ROOT = Path(__file__).resolve().parents[1]
PUBLISHED = [("xxx-ring-6.ham", "ring6-bc42-star.lq", "bc42.qec"),
             ("xxx-torus-6x6.ham", "torus6x6-bc42-star.lq", "bc42.qec")]


@pytest.fixture(scope="module")
def ring():
    return stack.load(*PUBLISHED[0])


def _fails(st):
    P = stack.payload(st)
    return [(L["id"], c["line"], c["how"]) for L in P["layers"] for c in L["checks"] if not c["ok"]]


def _edited(ring, **texts):
    return stack.load(*PUBLISHED[0], texts={**ring.texts, **texts})


# --------------------------------------------------------------------------- the published programs

@pytest.mark.parametrize("files", PUBLISHED)
def test_the_published_programs_pass_every_check(files):
    st = stack.load(*files)
    assert st.ok and not st.errors
    assert len(st.qec_findings) >= 20 and all(f.ok for f in st.qec_findings)
    assert st.report.findings and all(f.ok for f in st.report.findings)


@pytest.mark.parametrize("files", PUBLISHED)
def test_the_logical_circuit_is_what_the_compiler_writes(files):
    """The committed .lq is `lower`'s output for its own design: nobody edits it by hand."""
    h, q = ham.parse(stack.read(files[0])), qec.parse(stack.read(files[2]))
    text = stack.read(files[1])
    assert comp.lower(h, q, comp.head_of(text)) == text


def test_the_hamiltonian_is_read_as_written():
    h = ham.parse(stack.read("xxx-ring-6.ham"))
    assert h.n == 6 and len(h.terms) == 18 and h.steps == 100
    assert sorted({t.letters for t in h.terms}) == ["XX", "YY", "ZZ"]
    assert all(t.coef == 1 for t in h.terms)
    # each summand is on its own line, so a term knows which line wrote it
    assert {t.letters: t.line for t in h.terms} == {"XX": 5, "YY": 6, "ZZ": 7}
    assert [(L.letters, len(L.terms)) for L in h.layers()] == [("XX", 3), ("YY", 3), ("ZZ", 3)] * 2


def test_the_hamiltonian_language_reads_other_forms():
    h = ham.parse("\\lattice{chain}{4}\nh = 0.5\nH = \\sum_{\\langle i,j \\rangle} Z_i Z_j + h \\sum_i X_i\n")
    assert h.n == 4 and len(h.terms) == 3 + 4
    assert sorted(t.coef for t in h.terms) == [0.5] * 4 + [1.0] * 3
    with pytest.raises(LangError) as e:
        ham.parse("\\lattice{ring}{6}\nH = \\sum_{\\langle i,j \\rangle} X_i X_k\n")
    assert e.value.line == 2


def test_the_syndrome_protocol_is_the_published_schedule(ring):
    """The protocol's text, expanded, is the eight-layer schedule the catalogue compiles."""
    exp = ring.qec.expand("syndrome", ["A"])
    assert sum(o.kind == "cx" for o in exp) == 336
    ops = stack.circuit_ops(syndrome.memory_experiment(cg.ENTRIES[0].code, rounds=1, basis="Z").qasm)
    at, found = stack.align(ring.qec, ops)
    assert all(f.ok for f in found), found[0].how
    assert sum(1 for ln in at if ln) >= 336 + 84      # every cx, and every ancilla's reset and readout


# --------------------------------------------------------------------------- the wrong program is refused, at its line

def test_a_wrong_angle_is_refused_at_its_line(ring):
    st = _edited(ring, lq=ring.texts["lq"].replace("rz(0.02) B;", "rz(0.03) B;", 1))
    fails = _fails(st)
    assert not st.ok and fails == [("lq", 15, fails[0][2])] and "0.03" in fails[0][2] and "0.02" in fails[0][2]


def test_a_forgotten_cnot_is_refused(ring):
    lines = ring.texts["lq"].split("\n")
    assert lines[15].strip() == "cx A, B;"                  # line 16: the cx after the first rz
    st = _edited(ring, lq="\n".join(lines[:15] + lines[16:]))
    assert not st.ok and any(layer == "lq" for layer, _, _ in _fails(st))


def test_only_the_codes_instructions_exist(ring):
    """No Clifford+T here: an instruction is one the protocol file defines, on whole blocks."""
    st = _edited(ring, lq=ring.texts["lq"].replace("cx A, B;", "t A;", 1))
    (layer, line, how), = _fails(st)
    assert (layer, line) == ("lq", 14) and "`t` is not an instruction of this code" in how and "rz" in how
    st = _edited(ring, lq=ring.texts["lq"].replace("rz(0.02) B;", "rz(0.02) B[0];", 1))
    (layer, line, how), = _fails(st)
    assert (layer, line) == ("lq", 15) and "cannot be addressed" in how


def test_a_layer_the_code_cannot_address_is_refused_at_the_hamiltonian(ring):
    """A field on one spin would turn one logical qubit of a block: `rz` turns them all."""
    h = ham.parse(ring.texts["ham"].replace("+ Y_i Y_j", "+ Y_i Y_j + 0.3 Z_0"))
    with pytest.raises(comp.CompileError) as e:
        comp.lower(h, ring.qec, comp.head_of(ring.texts["lq"]))
    assert e.value.line == 6 and "not the same on every spin of block" in e.value.reason
    # the same field on every spin is a layer the code can do
    h = ham.parse(ring.texts["ham"].replace("\\bigr)", "\\bigr) + 0.3 \\sum_i Z_i"))
    text = comp.lower(h, ring.qec, comp.head_of(ring.texts["lq"]))
    assert "rz(0.006) A;" in text and stack.load(*PUBLISHED[0], texts={**ring.texts, "ham": h.text, "lq": text}).ok


THREE = """\\qubits{9}
H = 0.5 \\bigl( Z_0 X_3 Z_6 + Z_1 X_4 Z_7 + Z_2 X_5 Z_8 \\bigr)
\\evolve{t = 1, \\delta t = 0.01, order = 1}
"""
THREE_HEAD = """LOGICAL 1.0;
use "bc42.qec";
block B[3];
spin s[2][9];
place s[c][3*b + r] at B[b][3*c + r]  for c in 0..2, b in 0..3, r in 0..3;
"""


def test_a_term_on_three_spins_is_gathered_on_its_last_block(ring):
    """Each spin of a term in a block of its own: every block but the last gives the last its parity
    through one transversal cx, the last is rotated, and the cx are undone in reverse."""
    h = ham.parse(THREE)
    text = comp.lower(h, ring.qec, THREE_HEAD)
    body = [ln.strip() for ln in text.split("repeat")[1].splitlines()[1:-1] if not ln.strip().startswith("//")]
    assert body == ["h B[1];", "cx B[0], B[2];", "cx B[1], B[2];", "rz(0.01) B[2];", "cx B[1], B[2];", "cx B[0], B[2];", "h B[1];"]
    st = stack.load("three.ham", "three.lq", "bc42.qec", texts={"ham": THREE, "lq": text})
    assert st.ok, _fails(st)
    # a forgotten cx leaves a two-spin rotation, which the Hamiltonian does not ask for
    worse = text.replace("    cx B[0], B[2];\n", "", 1)
    assert not stack.load("three.ham", "three.lq", "bc42.qec", texts={"ham": THREE, "lq": worse}).ok
    # two spins of a term in one block: no transversal cx joins them
    with pytest.raises(comp.CompileError) as e:
        comp.lower(ham.parse(THREE.replace("X_3", "X_1").replace("X_4", "X_2").replace("X_5", "X_0")), ring.qec, THREE_HEAD)
    assert e.value.line == 2 and "both in block B[0]" in e.value.reason
    # a row of the last block shifted against the others is lined up by one cyclic shift
    turned = THREE.replace("Z_0 X_3 Z_6 + Z_1 X_4 Z_7 + Z_2 X_5 Z_8", "Z_0 X_3 Z_7 + Z_1 X_4 Z_8 + Z_2 X_5 Z_6")
    assert turned != THREE
    text = comp.lower(ham.parse(turned), ring.qec, THREE_HEAD)
    assert "shift(1, 0) B[0];  shift(1, 0) B[1];" in text


def test_a_hamiltonian_in_parts_is_simulated_part_by_part():
    """`H_1 = ...`, `H_2 = ...`: the groups of the product formula, in the order written."""
    src = ("\\qubits{4}\n"
           "H_1 = Z_0 Z_1 + Z_2 Z_3 + X_0 X_1\n"            # commuting: ZZ and XX on one bond
           "H_2 = Z_1 Z_2\n"
           "H_3 = X_2 + X_3\n"
           "\\evolve{t = 1, \\delta t = 0.1, order = 2}\n")
    h = ham.parse(src)
    assert h.parts == 3 and [t.part for t in h.terms] == [1, 1, 1, 2, 3, 3] and h.lines["H"] == 2
    # a part's supports are coloured on their own: Z_1 Z_2 fits beside nothing of H_1, and still comes after it
    assert [(L.letters, [h.terms[k].part for k in L.terms]) for L in h.layers()] == \
        [("ZZ", [1, 1]), ("XX", [1]), ("ZZ", [2]), ("X", [3, 3])]
    whole = ham.parse(src.replace("H_1 =", "H =").replace("\nH_2 =", " +").replace("\nH_3 =", " +"))
    assert whole.parts == 0 and sorted((t.coef, t.paulis) for t in whole.terms) == sorted((t.coef, t.paulis) for t in h.terms)
    # written whole, the same terms are grouped by the spins they share, and the one-site terms come last
    assert [L.letters for L in whole.layers()] == ["ZZ", "XX", "ZZ", "X"]
    for bad, line, why in ((src.replace("H_2 = Z_1 Z_2", "H_2 = Z_1 Z_2 + Y_2"), 3, "do not commute"),
                           (src.replace("H_2 =", "H_4 ="), 3, "numbered in order"),
                           (src.replace("H_3 = X_2 + X_3", "H = X_2 + X_3"), 4, "not both"),
                           (src.replace("H_3 = X_2 + X_3", "H_3 = X_2 + Z_1 Z_2"), 4, "also in H_2")):
        with pytest.raises(LangError) as e:
            ham.parse(bad)
        assert e.value.line == line and why in e.value.reason, (bad, e.value.reason)


def test_a_changed_coupling_needs_the_circuit_compiled_again(ring):
    half = ring.texts["ham"].replace("\\Delta = 1", "\\Delta = 0.5")
    st = _edited(ring, ham=half)
    assert [(layer, line) for layer, line, _ in _fails(st)] == [("lq", 28)]      # the first ZZ rotation
    again = comp.lower(ham.parse(half), ring.qec, comp.head_of(ring.texts["lq"]))
    assert "rz(0.01) B;" in again and _edited(ring, ham=half, lq=again).ok


def test_a_protocol_that_does_not_do_what_it_says_is_refused(ring):
    """`implements` is checked, not trusted."""
    q = ring.texts["qec"]
    for old, new, where in (
            ("for q in data { cx A.q, B.q; }", "for q in data { cx B.q, A.q; }", "cx"),           # reversed CNOT
            ("for q in data { sdg A.q; }", "for q in data { s A.q; }", "s"),                       # S for S-dagger
            ("move A.(b, i, j) -> A.(b, i + dr, j + ds)", "move A.(b, i, j) -> A.(b, i + dr, j)", None)):
        assert q.count(old) == 1, old
        st = _edited(ring, qec=q.replace(old, new))
        bad = [f for f in st.qec_findings if not f.ok]
        if where is None:
            continue                # shifting rows only is still an automorphism: it is the claim that is checked
        assert bad and bad[0].protocol == where, (old, [f.claim for f in bad])
        assert bad[0].line == st.qec.protocols[where].impl_line


def test_a_compiled_circuit_that_is_not_the_protocol_is_refused(ring):
    ops = stack.circuit_ops(syndrome.memory_experiment(cg.ENTRIES[0].code, rounds=1, basis="Z").qasm)
    i = next(k for k, (name, _) in enumerate(ops) if name == "cx")
    ops[i], ops[i + 1] = ops[i + 1], ops[i]
    _, found = stack.align(ring.qec, ops)
    assert not found[0].ok and "not the protocol's next" in found[0].how


# --------------------------------------------------------------------------- what a page shows

def test_the_payload_links_the_layers_line_to_line(ring):
    qasm = syndrome.memory_experiment(cg.ENTRIES[0].code, rounds=1, basis="Z").qasm
    ops = stack.circuit_ops(qasm)
    P = stack.payload(ring, ops, machine="Cyclone x")
    assert [L["id"] for L in P["layers"]] == ["ham", "lq", "qec", "low"]
    for L in P["layers"][:3]:
        text = stack.read({"ham": PUBLISHED[0][0], "lq": PUBLISHED[0][1], "qec": PUBLISHED[0][2]}[L["id"]])
        assert "\n".join("".join(t for _, t in spans) for spans in L["lines"]) == text      # the text itself, nothing lost
        assert L["checks"] and all(c["ok"] for c in L["checks"])
    # an rz line -> the Hamiltonian line of the term it performs; a logical line -> its protocol
    assert P["links"]["lq:ham"]["15"] == [5] and P["links"]["lq:ham"]["22"] == [6] and P["links"]["lq:ham"]["28"] == [7]
    rz = ring.qec.protocols["rz"]
    assert P["links"]["lq:qec"]["15"] == [rz.line] and P["protocols"]["rz"] == [rz.line, rz.end]
    syn = P["protocols"]["syndrome"]
    # every operation of the compiled circuit -> the line of the syndrome protocol it comes from
    assert len(P["op_qec"]) == 483 and all(syn[0] < ln <= syn[1] for ln in P["op_qec"].values())
    # the machine programme is the round of error correction that ends every instruction: every line of the body holds it
    assert P["here"] == sorted({i.line for i in ring.lq.body}) and "syndrome" not in stack.read(PUBLISHED[0][1])
    # a design page links by the circuit operation's own number
    S = stack.payload(ring, ops, op_ids=[100 + i for i in range(len(ops))])
    assert len(S["op_qec"]) == 483 and min(map(int, S["op_qec"])) >= 100


def test_the_page_checker_links_an_edited_text_to_the_pages_circuit(ring):
    """What a design page sends: its own circuit, by operation number.  The answer links them."""
    ops = stack.circuit_ops(syndrome.memory_experiment(cg.ENTRIES[0].code, rounds=1, basis="Z").qasm)
    req = {"texts": ring.texts, "circuit": [[n, list(q)] for n, q in ops], "op_ids": [7 + i for i in range(len(ops))],
           "compiled": "syndrome", "machine": "Cyclone x", "note": "a note"}
    r = json.loads(web.check(json.dumps(req)))
    assert r["ok"] and len(r["op_qec"]) == 483 and min(map(int, r["op_qec"])) >= 7
    assert r["machine"] == "Cyclone x" and r["note"] == "a note" and r["here"]
    # a protocol edited away from the circuit the machine runs: refused, on the protocol
    lines = ring.texts["qec"].split("\n")
    syn = ring.qec.protocols["syndrome"]
    cut = next(i for i in range(syn.line, syn.end) if "cx " in lines[i])
    broken = "\n".join(lines[:cut] + lines[cut + 1:])
    r = json.loads(web.check(json.dumps({**req, "texts": {**ring.texts, "qec": broken}})))
    assert not r["ok"] and any(not c["ok"] for c in r["layers"][2]["checks"])


def test_the_page_checker_answers_in_json_and_never_raises(ring):
    r = json.loads(web.check(json.dumps({"texts": ring.texts})))
    assert r["ok"] and r["counts"]["cx"] == 23604
    r = json.loads(web.check(json.dumps({"texts": {**ring.texts, "ham": "\\lattice{ring}{"}})))
    assert not r["ok"] and [(c["line"], c["ok"]) for c in r["layers"][0]["checks"]] == [(1, False)]
    r = json.loads(web.check(json.dumps({"texts": {**ring.texts, "ham": ring.texts["ham"].replace("+ Y_i Y_j", "+ Y_i Y_j + 0.3 Z_0")},
                                         "lower": True})))
    assert not r["ok"] and any(c["line"] == 6 and "block" in c["how"] for c in r["layers"][0]["checks"] if not c["ok"])


def test_the_page_checker_runs_from_its_bundle_alone(tmp_path):
    """The page's Python is `web.bundle()` and nothing else of the repository (it runs in the
    browser): a new import in a language module must be added to `web.FILES`."""
    for rel, text in web.bundle().items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text, encoding="utf-8", newline="\n")
    req = tmp_path / "request.json"
    req.write_text(json.dumps({"texts": stack.load(*PUBLISHED[0]).texts}), encoding="utf-8")
    code = ("import sys, json; sys.path[:] = [p for p in sys.path if 'site-packages' not in p and p not in ('', '.')]; "
            f"sys.path.insert(0, {str(tmp_path)!r}); import qccd.hamsim.lang.web as w; "
            f"r = json.loads(w.check(open({str(req)!r}, encoding='utf-8').read())); "
            "print(r['ok'], w.__file__, sorted(m for m in sys.modules if m.startswith('qccd')))")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=tmp_path, env={"SYSTEMROOT": "C:\\Windows"})
    assert out.returncode == 0, out.stderr[-800:]
    assert out.stdout.startswith("True") and str(tmp_path) in out.stdout
    loaded = set(re.findall(r"'(qccd[\w.]*)'", out.stdout))
    assert loaded <= {rel[:-3].replace("/", ".").removesuffix(".__init__") for rel in web.FILES}, loaded


# --------------------------------------------------------------------------- the one template, with layers

def _small_page(tmp_path, **kw):
    from qccd.arch import load
    from qccd.compile import build
    from qccd.cost import corrected_model
    from qccd.verify import replay
    from qccd.viz.render import render_html
    arch = load(ROOT / "arch" / "chain.arch.json")
    prog = build(arch, "walk", 2)
    model = corrected_model()
    res = replay(prog, arch, model, check_rules=False)
    return render_html(arch, prog, res, model, tmp_path / f"{len(kw)}.html", **kw).read_text(encoding="utf-8")


def test_a_design_page_carries_its_layers_and_every_other_page_is_unchanged(tmp_path, ring):
    from qccd.viz import render as R
    source = {"name": "c.qasm", "lines": ["OPENQASM 2.0;"], "ops": [], "realises": {}, "toward": {}, "after": {}}
    plain = _small_page(tmp_path, source=source)
    page = _small_page(tmp_path, source=source, layers=stack.payload(ring, []))
    assert 'name="qccd-page-layers"' not in plain and "QCCDLayers" not in plain
    assert f'<meta name="qccd-page-layers" content="{R.layers_stamp()}">' in page and "window.QCCDLayers = {mount, checker}" in page
    # the address of the texts' checker rides in the layers: the view then edits and checks them
    checked = _small_page(tmp_path, source=source, layers={**stack.payload(ring, []), "check": site.CHECKER})
    assert '"check":"../check/worker.js"' in checked.replace('": "', '":"')
    assert f'<meta name="qccd-page" content="{R.page_stamp()}">' in page and f'content="{R.page_stamp()}"' in plain
    data = json.loads(re.search(r'<script id="data" type="application/json">(.*?)</script>', page, re.S).group(1))
    assert [L["id"] for L in data["layers"]["layers"]] == ["ham", "lq", "qec", "low"]
    # the layers are an addition after everything else: without them the page is the page it was
    blob = re.compile(r'<script id="data" type="application/json">.*?</script>', re.S)
    stripped = page[:page.index('<meta name="qccd-page-layers"')] + page[page.rindex("\n</body>"):]
    assert blob.sub("", stripped) == blob.sub("", plain)
    was = json.loads(blob.search(plain).group(0).split(">", 1)[1].rsplit("<", 1)[0])
    assert {k: v for k, v in data.items() if k != "layers"} == was
    with pytest.raises(ValueError, match="needs source="):
        _small_page(tmp_path, source=None, layers=stack.payload(ring, []))


def test_a_built_page_is_given_its_layers_as_render_html_gives_them(tmp_path, ring):
    """`retemplate(page, layers=...)`: the texts beside a programme (a note, the links between the
    pages of one step) change without the programme being compiled and judged again."""
    from qccd.viz import render as R
    source = {"name": "c.qasm", "lines": ["OPENQASM 2.0;"], "ops": [], "realises": {}, "toward": {}, "after": {}}
    plain = _small_page(tmp_path, source=source)
    one = {**stack.payload(ring, []), "note": "one note"}
    two = {**one, "note": "<a href=\"x.html\">another</a>"}
    page_one = _small_page(tmp_path, source=source, layers=one)
    page_two = _small_page(tmp_path, source=source, layers=two)
    assert R.retemplate(page_one, layers=two) == page_two, "not the page render_html(layers=...) writes"
    assert R.retemplate(plain, layers=one) == page_one
    assert R.retemplate(page_two, layers={}) == plain, "the Layers view is taken away again"
    assert R.retemplate(page_two) == page_two
    with pytest.raises(ValueError, match="needs a page with its circuit"):
        R.retemplate(_small_page(tmp_path), layers=one)


def _published_stacks():
    for e in cg.ENTRIES:
        st = cg.stack_of(e, next(i for i in cg.INSTANCES if i.id == e.instance))
        if st is not None:
            yield e.id, st


def test_every_highlighted_word_of_every_layer_has_its_card():
    """One way to draw a program, in every layer: a step's word is a tag, a word of the grammar
    is coloured, and each of them is explained -- what it is, what it means, how it is written."""
    seen = set()
    for name, st in _published_stacks():
        P = stack.payload(st, [])
        for L in P["layers"]:
            for ln in L["lines"]:
                for cls, text in ln:
                    if cls in ("kw", "kind", "pauli", "tex") or cls.startswith("tg-"):
                        note = L["notes"].get(text.strip())
                        assert note, f"{name} {L['id']}: {text.strip()!r} is highlighted and has no card"
                        assert note["t"] and note["d"] and note.get("f"), (L["id"], text)
                        if cls.startswith("tg-"):
                            assert cls[3:] in stack.TAGS and note["k"] == cls[3:], (L["id"], text, cls, note)
                            seen.add((L["id"], cls[3:]))
    # the logical circuit and the protocols use the same kinds of step, in the same colours
    # (no error correction in the logical circuit: its tag is the protocols')
    assert {k for layer, k in seen if layer == "lq"} == {"gate", "rot", "move"}
    assert {k for layer, k in seen if layer == "qec"} == set(stack.TAGS)


def test_a_tag_is_a_step_not_a_name_that_spells_one(ring):
    ins = ring.qec.instructions()
    tags = lambda lang, line: [t for c, t in stack.paint(lang, line, ins) if c.startswith("tg-")]
    assert tags("lq", "spin s[2][6];") == [] and tags("lq", "place s[c][2*i]   at A[3*c + i]  for c in 0..2;") == []
    assert tags("lq", "    h A;  h B;") == ["h", "h"] and tags("lq", "    s A;  s B;") == ["s", "s"]
    assert tags("qec", "code bc42 as BicycleChain { l = 3; m = 7; a = 1 + y^3 + x*y^2 + x*y^4; }") == []
    assert tags("qec", "    for (i, j) in cells { cx X[i, j], A.(0, i + 1, j + 4);  cx A.(1, i, j), Z[i, j]; }") == ["cx", "cx"]
    assert tags("qec", "protocol s(A) : transversal") == ["s"] and tags("qec", "    retry rz(A; 2 * theta) on odd rows of m;") == ["rz"]


def test_the_hamiltonian_is_shown_as_math_not_as_latex():
    for name, st in _published_stacks():
        L = stack.payload(st, [])["layers"][0]
        text = st.texts["ham"].split("\n")
        assert L["id"] == "ham" and len(L["math"]) == len(text) == len(L["lines"])
        shown = re.sub(r"<[^>]+>", "", "\n".join(L["math"]))
        assert "\\" not in shown and "_" not in shown and "{" not in shown, name      # no LaTeX left to read
        math = "\n".join(L["math"])
        assert "&Sigma;" in math and "<sub>" in math and "&Delta;" in math
        # the words of the math carry their cards, as a painted word does
        for w in ("\\lattice", "\\sum", "\\evolve", "X", "Y", "Z", "H", "t", "\\delta t", "order", "J", "\\Delta"):
            assert f'data-w="{w}"' in math and w in L["notes"], (name, w)
        # every data-w names a note
        assert set(re.findall(r'data-w="([^"]+)"', math)) <= set(L["notes"])
    line = stack.math_line("    + \\frac{1}{2} h \\sum_i Z_i  % a field", {"\\sum", "Z"})
    assert "(<span class=\"ly-t-num\">1</span>)/(<span class=\"ly-t-num\">2</span>)" in line and "a field" in line
    assert 'data-w="h"' not in line and "<sub>" in line


def test_the_layers_files_are_not_in_the_page_stamp():
    """Editing js/layers.js rebuilds the pages that carry layers, and no other page."""
    from qccd.viz import render as R
    assert not set(R.LAYERS_JS) & set(R.ENGINE_JS + R.EDITOR_JS)
    assert R._TEMPLATE.count("__STAGE3D__") == 1 and "layers" not in R._TEMPLATE.lower().split("__editor__")[-1]
    assert not [bad for bad in R.FORBIDDEN if bad in R._layers_block()]


def test_every_control_of_the_layers_widget_is_declared():
    """The agent-interface rule: a control ships with its sentence (docs/agent-interface.md)."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    declared = set(re.findall(r"'(layers-[a-z]+)': \{t:", js))
    used = {"layers" + s for s in re.findall(r"HINT \+\s*'(-[a-z]+)", js)} | set(re.findall(r"data-hint', '(layers-[a-z]+)'", js))
    assert used and used <= declared, sorted(used - declared)


def _plain(html: str) -> str:
    return re.sub(r"<[^>]+>", "", html).replace("&#8239;", " ").replace("&minus;", "-")


def test_the_hamiltonian_is_written_out_on_its_lattice(ring):
    """Under the Hamiltonian's text: every Pauli product with its number, a row for each layer of
    the product formula, and the line of the logical rotation that performs the row."""
    C = stack.payload(ring)["layers"][0]["concrete"]
    assert (C["spins"], C["terms"], len(C["rows"])) == (6, 18, 6) and sum(r["terms"] for r in C["rows"]) == 18
    assert [_plain(r["math"]) for r in C["rows"][:2]] == ["X0X1 + X2X3 + X4X5", "Y0Y1 + Y2Y3 + Y4Y5"]
    assert _plain(C["rows"][3]["math"]) == "X1X2 + X3X4 + X0X5"                    # the second group of bonds
    rz = {i.line for i in ring.lq.body if i.name == "rz"}
    assert [r["lq"] for r in C["rows"]] == sorted(rz)                              # one rotation a row, in order
    # a number that is not 1 is written, once for the row
    half = ring.texts["ham"].replace("\\Delta = 1", "\\Delta = 0.5")
    again = comp.lower(ham.parse(half), ring.qec, comp.head_of(ring.texts["lq"]))
    C2 = stack.payload(_edited(ring, ham=half, lq=again))["layers"][0]["concrete"]
    assert _plain(C2["rows"][2]["math"]) == "0.5 (Z0Z1 + Z2Z3 + Z4Z5)" and C2["rows"][2]["sign"] == "+"
    # a text whose circuit was not compiled again still writes its Hamiltonian out
    assert len(stack.payload(_edited(ring, ham=half))["layers"][0]["concrete"]["rows"]) == 6


def _blocks(flow):
    out = []
    for n in flow["nodes"]:
        out += n["body"] if n["tag"] == "repeat" else [n]
    return out


def test_the_evolution_circuit_is_read_from_the_logical_circuit(ring):
    """The flow under the Hamiltonian is the logical circuit in blocks, by the kind each
    instruction has in the protocol file: nothing in it is written for one compilation scheme.
    A block is a run of rotations with the Cliffords and shifts around it; error correction is
    not a block, since the logical circuit does not write it."""
    P = stack.payload(ring)
    F = P["flow"]
    assert F["under"] == "ham" and [w["name"] for w in F["wires"]] == ["A", "B"]
    rep = [n for n in F["nodes"] if n["tag"] == "repeat"]
    assert len(rep) == 1 and rep[0]["count"] == 100 and rep[0]["line"] == ring.lq.lines["repeat"]
    body = rep[0]["body"]
    assert [b["tag"] for b in body] == ["rot"] * 6 + ["move"] and F["blocks"] == 7 and F["correct"] == "syndrome"
    assert [_plain(b["short"]) for b in body] == ["XX", "YY", "ZZ", "XX", "YY", "ZZ", "shift"]
    assert set(b["tag"] for b in _blocks(F)) <= set(stack.TAGS)
    # every instruction of the circuit is in exactly one block, in order
    lines = [ln for b in body for ln in b["lines"]]
    assert lines == sorted({i.line for i in ring.lq.body})
    # a rotation block is titled by what `logical.verify` found it performs, and linked by its rotation
    first = body[0]
    assert _plain(first["title"]) == "XX rotations" and _plain(first["math"]) == "X0X1 + X2X3 + X4X5"
    assert first["key"] == [first["line"]] == [15] and first["angle"] == "0.02"
    assert [s[1] for s in first["steps"]] == ["h", "cx", "rz", "cx", "h"]
    # what a box of the circuit says: the Pauli pattern and the angle, an instruction's name and numbers
    assert [(_plain(b["short"]), b["sub"]) for b in (first, body[1], body[-1])] == [("XX", "0.02"), ("YY", "0.02"), ("shift", "(1, 0)")]
    # a block ends with the instructions that undo its own: YY is sdg h cx | rz | cx h s, and the
    # shift that opens the second group stays open until the block of its own at the end
    assert [s[1] for s in body[1]["steps"]] == ["sdg", "h", "cx", "rz", "cx", "h", "s"] and [s[1] for s in body[3]["steps"]][0] == "shift"
    assert (F["nodes"][0]["tag"], F["nodes"][0]["short"]) == ("prep", "place")
    # every block holds what the page's machine executes: the round that ends each of its instructions
    assert all(b.get("here") for b in body) and not F["nodes"][0].get("here")
    assert body[-1]["wires"] == ["A"] and _plain(body[-1]["title"]) == "shift(1, 0) A"
    # every instruction tag of a block has its card in the logical circuit's notes, and every
    # Pauli letter under the Hamiltonian the card the Hamiltonian's text gives it
    notes = P["layers"][1]["notes"]
    assert not [s for b in _blocks(F) for s in b["steps"] if s[1] not in notes or s[0] not in stack.TAGS]
    under = " ".join([b.get("math", "") + b["title"] for b in _blocks(F)] + [r["math"] for r in P["layers"][0]["concrete"]["rows"]])
    letters = re.findall(r'<span class="ly-t-pauli"( data-w="([XYZ])")?>', under)
    assert len(letters) > 60 and all(w in P["layers"][0]["notes"] for _, w in letters)


def test_the_evolution_circuit_follows_the_compilation_scheme(ring):
    """Compile the same Hamiltonian with the second-order formula: the same reader draws its flow."""
    second = ring.texts["ham"].replace("order = 1", "order = 2")
    text = comp.lower(ham.parse(second), ring.qec, comp.head_of(ring.texts["lq"]))
    st = _edited(ring, ham=second, lq=text)
    assert st.ok
    body = next(n for n in stack.payload(st)["flow"]["nodes"] if n["tag"] == "repeat")["body"]
    rots = [b for b in body if b["tag"] == "rot"]
    assert len(rots) == 12 and {b["angle"] for b in rots} == {"0.01"}              # each layer twice, at half the angle
    assert [_plain(b["math"]) for b in rots] == [_plain(b["math"]) for b in reversed(rots)]      # forth and back
    # an array of code blocks is one wire
    torus = stack.payload(stack.load(*PUBLISHED[1]))
    assert [w["label"] for w in torus["flow"]["wires"]] == ["A[0..5]", "B[0..5]"]
    big = next(n for n in torus["flow"]["nodes"] if n["tag"] == "repeat")["body"][0]
    assert big["terms"] == 18 and big["more"] == 18 - stack.FLOW_TERMS
    # a circuit that cannot be read has no flow, and the page still has its layers
    broken = stack.payload(_edited(ring, lq=ring.texts["lq"].replace("repeat 100 {", "repeat 100")))
    assert "flow" not in broken and len(broken["layers"]) == 3


def _unitary(h, parts, n):
    """The product of the layers of `parts` (a list of (layers, times)), as a matrix: a rotation of a term
    is exp(-i coefficient * dt * share * Pauli), as `rz` of twice that angle turns."""
    import numpy as np
    one = {"I": np.eye(2), "X": np.array([[0, 1], [1, 0]]), "Y": np.array([[0, -1j], [1j, 0]]), "Z": np.diag([1, -1])}
    dt = h.evolve["dt"]

    def rot(term, w):
        P = np.eye(1)
        on = dict(term.paulis)
        for q in range(n):
            P = np.kron(P, one[on.get(q, "I")])
        a = term.coef * dt * w
        return np.cos(a) * np.eye(2 ** n) - 1j * np.sin(a) * P

    U = np.eye(2 ** n, dtype=complex)
    for seq, times in parts:
        S = np.eye(2 ** n, dtype=complex)
        for L, w in seq:
            for k in L.terms:
                S = rot(h.terms[k], w) @ S
        U = np.linalg.matrix_power(S, times) @ U
    return U


MERGE_CASES = {
    # a transverse-field Ising chain: both ZZ layers commute, so a merged step plays every layer once
    "ising": ("\\qubits{4}\nH = Z_0 Z_1 + Z_2 Z_3 + Z_1 Z_2 + 0.7 X_0 + 0.7 X_1 + 0.7 X_2 + 0.7 X_3\n"
              "\\evolve{t = 0.5, \\delta t = 0.1, order = 2}\n", [1.0, 1.0, 1.0]),
    # Heisenberg bonds: the second bond colour does not commute with the first, so it stays in two halves
    "heisenberg": ("\\qubits{4}\nH = X_0 X_1 + Y_0 Y_1 + Z_0 Z_1 + X_2 X_3 + Y_2 Y_3 + Z_2 Z_3 + X_1 X_2 + Y_1 Y_2 + Z_1 Z_2 + 0.3 Z_0\n"
                   "\\evolve{t = 0.5, \\delta t = 0.1, order = 2}\n", None),
    # parts whose layers do not commute with the one before
    "parts": ("\\qubits{4}\nH_1 = Z_0 Z_1 + Z_2 Z_3 + X_0 X_1\nH_2 = Z_1 Z_2\nH_3 = X_2 + X_3\n"
              "\\evolve{t = 0.4, \\delta t = 0.1, order = 2}\n", None),
}


@pytest.mark.parametrize("case", sorted(MERGE_CASES))
def test_a_merged_formula_is_the_same_evolution(case):
    """`logical.formula(h, True)` is what a merged circuit is held to, so it is held to this: the matrix of
    `first`, `repeat N - 1`, `last` is the matrix of the N steps as written, to rounding."""
    import numpy as np
    src, shares = MERGE_CASES[case]
    h = ham.parse(src)
    plain, merged = logical.formula(h), logical.formula(h, True)
    assert list(plain) == ["body"] and list(merged) == ["first", "body", "last"]
    N = h.steps
    U = _unitary(h, [(plain["body"], N)], h.n)
    V = _unitary(h, [(merged["first"], 1), (merged["body"], N - 1), (merged["last"], 1)], h.n)
    assert np.abs(U - V).max() < 1e-12
    # and it is not the same matrix by accident: one more repeat, or an end left out, is another evolution
    assert np.abs(U - _unitary(h, [(merged["first"], 1), (merged["body"], N), (merged["last"], 1)], h.n)).max() > 1e-3
    assert np.abs(U - _unitary(h, [(merged["first"], 1), (merged["body"], N - 1)], h.n)).max() > 1e-3
    # fewer rotations a step than the formula as written, and never more
    count = lambda seq: sum(len(L.terms) for L, _ in seq)
    assert count(merged["body"]) < count(plain["body"])
    if shares is not None:
        assert [w for _, w in merged["body"]] == shares
        assert 2 * count(merged["body"]) == count(plain["body"])
    else:
        assert 0.5 in [w for _, w in merged["body"]]                      # a layer that does not commute stays in halves


def test_a_formula_with_nothing_to_merge_is_refused(ring):
    with pytest.raises(ValueError, match="order 1"):
        logical.formula(ring.ham, True)
    with pytest.raises(comp.CompileError) as e:
        comp.lower(ring.ham, ring.qec, comp.head_of(ring.texts["lq"]), merge=True)
    assert "order 1" in e.value.reason
    one = ham.parse(ring.texts["ham"].replace("order = 1", "order = 2").replace("t = 1,", "t = 0.01,"))
    assert one.steps == 1
    with pytest.raises(ValueError, match="two steps"):
        logical.formula(one, True)


def test_the_compiler_writes_a_merged_formula_and_the_checker_holds_the_circuit_to_it(ring):
    """`lower(..., merge=True)`: `first { }`, `repeat N - 1 { }`, `last { }`.  The default is unchanged."""
    second = ring.texts["ham"].replace("order = 1", "order = 2")
    h, head = ham.parse(second), comp.head_of(ring.texts["lq"])
    plain = comp.lower(h, ring.qec, head)
    assert "first {" not in plain and plain == comp.lower(h, ring.qec, head, merge=False)
    text = comp.lower(h, ring.qec, head, merge=True)
    prog = logical.parse(text, ring.qec.instructions())
    N = h.steps
    assert prog.repeat == N - 1 and prog.first and prog.body and prog.last
    assert prog.written() == [*prog.first, *prog.body, *prog.last] and prog.part("last").body == prog.last
    rep = logical.verify(prog, ring.qec, h)
    assert rep.ok and {f.claim.split(":")[0] for f in rep.findings} >= {"first", "repeat", "last"}
    rz = lambda items: sum(1 for i in items if i.name == "rz")
    was = rz(logical.parse(plain, ring.qec.instructions()).body)
    assert rz(prog.body) < was and rz(prog.first) + (N - 1) * rz(prog.body) + rz(prog.last) < N * was
    assert rep.parts["first"]["rotations"] and rep.parts["last"]["rotations"]
    # every part is linked to the Hamiltonian's terms, line by line
    st = _edited(ring, ham=second, lq=text)
    assert st.ok, _fails(st)
    assert all(i.line in st.report.links for i in prog.written() if i.name == "rz")
    # the page draws the two ends once, around the repeat
    nodes = stack.payload(st)["flow"]["nodes"]
    tags = [n["tag"] for n in nodes]
    at = tags.index("repeat")
    assert tags[0] == "prep" and 1 < at < len(tags) - 1 and nodes[at]["count"] == N - 1
    shown = {ln for n in nodes for b in (n["body"] if n["tag"] == "repeat" else [n]) for ln in b["lines"]}
    assert {i.line for i in prog.written()} <= shown

    def refused(wrong: str, why: str):
        assert wrong != text
        try:
            r = logical.verify(logical.parse(wrong, ring.qec.instructions()), ring.qec, h)
        except LangError as e:
            assert why in e.reason, e.reason
            return
        bad = [f.claim + ": " + f.how for f in r.findings if not f.ok]
        assert bad and why in bad[0], bad

    a, b, c = text.index("first {"), text.index(f"repeat {N - 1} {{"), text.index("last {")
    refused(text.replace(f"repeat {N - 1} {{", f"repeat {N} {{"), "steps the evolution asks for")
    refused(text.replace(f"repeat {N - 1} {{", f"repeat {N - 2} {{"), "steps the evolution asks for")
    refused(text[:a] + text[b:], "first: no rotation of its layers is left out")
    refused(text[:c], "last: no rotation of its layers is left out")
    refused(text[:c] + "last {\n}\n", "last: no rotation of its layers is left out")
    refused(text[:a] + "first" + text[b + len(f"repeat {N - 1}"):c] + "\n" + text[b:], "first: ")       # a repeat as the first part
    refused(plain.replace(f"repeat {N} {{", f"first {{\n}}\n\nrepeat {N - 1} {{") + "\nlast {\n}\n", "first: ")   # steps as written
    m = re.search(r"rz\(([^)]+)\)", text[c:])
    refused(text[:c] + text[c:].replace(m.group(0), f"rz({show(2 * float(m.group(1)))})", 1), "the Hamiltonian's term needs")
    refused(text[:c] + text[c:].replace("last {\n", "last {\n    h A;\n", 1), "last: ")
    refused(text + "\nrepeat 2 {\n}\n", "one `repeat N { ... }`")
    refused(text[:a] + text[c:].replace("last {", "first {") + "\n" + text[a:c], "comes once, before")
    refused(text[:b] + text[c:] + "\n" + text[b:c], "comes once, after")
    refused(text[:b], "comes the `repeat N { ... }`")


def test_the_evolution_circuit_is_drawn_left_to_right():
    """A circuit is drawn with its wires horizontal and time running to the right (the project
    lead, 2026-12-09: a first drawing ran downward).  As written it is one line that scrolls
    sideways; it goes on in rows only where the fit finds the column wide enough for a row to read
    as a circuit -- in a narrow column rows are a column of blocks again."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    css = (ROOT / "qccd" / "viz" / "js" / "layers.css").read_text(encoding="utf-8")
    row = re.search(r"\.ly-fx\{([^}]*)\}", css).group(1)
    assert "display:flex" in row and "flex-wrap:nowrap" in row and "overflow-x:auto" in row and "flex-direction" not in row
    assert re.search(r"\.ly-fx\.ly-rows\{[^}]*flex-wrap:wrap", css)
    assert re.search(r"\.ly-fl\{[^}]*position:sticky;left:0", css)       # the wire names stay in view
    assert "function flowFollow()" in js                                 # and the circuit follows its position
    # a wire is a horizontal line through every cell, at its own height
    assert re.search(r"\.ly-hw\{[^}]*left:0;right:0;height:2px", css) and "class=\"ly-hw\" style=\"top:" in js
    assert "time runs left to right" in js and "time runs down" not in js
    # rows are the fit's to give, and it gives them to a wide column only
    fit = js.split("function flowFit(force) {")[1].split("\n    }\n")[0]
    limits = re.search(r"const FIT = \{gates: \{rows: (\d+), width: (\d+)\}, boxes: \{rows: (\d+), width: (\d+)\}\};", js)
    assert limits and all(int(x) <= 4 for x in limits.group(1, 3)) and all(int(x) >= 300 for x in limits.group(2, 4))
    assert "r === 1 || (r <= FIT[name].rows && w >= FIT[name].width)" in fit and fit.rstrip().endswith("face('boxes', false);")


def test_the_evolution_circuit_shows_as_much_as_there_is_room_for(ring):
    """The project lead, 2026-12-09: "make it smarter: when possible, show as much detail as
    possible".  A block carries its instructions one by one with the wires each acts on, so the
    page can draw it gate by gate; the fit tries that face first and the small boxes second."""
    body = next(n for n in stack.payload(ring)["flow"]["nodes"] if n["tag"] == "repeat")["body"]
    xx, zz = body[0], body[2]
    # the ring: Cliffords on each block, a two-block gate control first, the rotation on B
    assert [o[1:] for o in xx["ops"]] == [["h", ["A"], 1], ["h", ["B"], 1], ["cx", ["A", "B"], 1], ["rz", ["B"], 1],
                                          ["cx", ["A", "B"], 1], ["h", ["A"], 1], ["h", ["B"], 1]]
    assert [o[1] for o in zz["ops"]] == ["cx", "rz", "cx"] and {o[0] for o in xx["ops"]} == {"gate", "rot"}
    # the torus: an array of blocks is one wire, and gates in a row on it are one, counted
    T = stack.payload(stack.load(*PUBLISHED[1]))["flow"]
    first = next(n for n in T["nodes"] if n["tag"] == "repeat")["body"][0]
    assert all(set(o[2]) <= {"A", "B"} for o in first["ops"]) and max(o[3] for o in first["ops"]) > 1
    assert sum(o[3] for o in first["ops"] if o[1] == "rz") == 6
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    css = (ROOT / "qccd" / "viz" / "js" / "layers.css").read_text(encoding="utf-8")
    assert "for (const name of ['gates', 'boxes'])" in js and "new ResizeObserver(() => flowFit(false))" in js
    # the frame of a block drawn gate by gate lets the wires show through, whatever it is marked with
    assert re.search(r":where\(\.ly-fx\.ly-g\) \.ly-fb:not\(\.ly-nog\)\{[^}]*background:color-mix\(in srgb,var\([^)]*\) \d+%,transparent\)", css)
    assert re.search(r"\.ly-fx\.ly-g \.ly-fb\.ly-cur:not\(\.ly-nog\)\{background:rgba\(", css)


def test_the_circuit_has_a_position_and_play_passes_every_block(ring):
    """The project lead, 2026-12-09: "XX/YY/ZZ were never highlighted".  The machine programme of
    a page animates the syndrome round only, and every syndrome line was amber at once while the
    rotations never were.  The page keeps where the circuit is: one block is amber, and Play
    passes every block in turn -- a block the machine does not animate is shown for a moment."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    ad = js.split("function studio(S0) {")[1]
    for piece in ("let ORDER = [], POS = -1", "function advance()", "function dwell()", "function arrive()", "function roundEnd()", "function jump(line)",
                  "const basePlay = playBtn.onclick;", "W.setCursor({qec: q && on ? [q] : [], low: lowOf(ORDER[POS].lines, on ? S.compiled : ''), lq: ORDER[POS].lines}, follow);",
                  "else if (layer === 'lq') jump(line);", "POS = nextAnimated();"):
        assert piece in ad, piece
    # a page with no animated block keeps the old behaviour, and the reader is told what is not animated
    assert "if (ORDER.some((b) => b.here)) POS = 0; else ORDER = [];" in ad
    assert "Not animated: the machine programme of this page does not hold this block yet" in js
    assert "amber: where the circuit is" in js and "amber: executing now" not in js
    # the rotation blocks are animated by the round that ends their instructions; the preparation is not
    F = stack.payload(ring)["flow"]
    assert [(n["tag"], bool(n.get("here"))) for n in _blocks(F)[:3]] == [("prep", False), ("rot", True), ("rot", True)]
    assert "Animated: the round of error correction" in js


def test_on_a_whole_step_the_amber_block_is_what_the_machine_executes():
    """The project lead, 2026-12-09: "the animation is still one syndrome round of one code block.
    Play walks the blocks, but the rotations' own gates have no machine programme yet."  On a page
    whose machine runs a whole step nothing is walked: every frame has the logical lines and the
    protocol lines of the operations it executes, a click on a block seeks to its first
    instruction, and a block says how much of it the page animates."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    ad = js.split("function studio(S0) {")[1]
    for piece in ("STEP = D.step && D.step.on ? D.step : null;", "if (!S.flow || !S.machine || STEP) return;",
                  "a.add(STEP.lq[k]);", "if (FIRSTLQ[STEP.lq[k]] === undefined) FIRSTLQ[STEP.lq[k]] = i;",
                  "if (got[k] === need[k]) share[STEP.lq[k]][0]++;", "STEP.share = share;",
                  "W.setCursor({qec: FQ[frame] || [], low: FW[frame] || [], lq: FL[frame] && FL[frame].length ? FL[frame] : start}, follow);",
                  "else if (layer === 'lq' && STEP) toLines([line]);",
                  "onBlock(lines) {", "if (STEP) toLines(lines);", "prepare(D) { index(D); }",
                  "S0.step ? {step: {registers: S0.step.registers}} : {}"):
        assert piece in ad, piece
    assert "if (opts.prepare) opts.prepare(S);" in js and "opts.onBlock(g.getAttribute('data-lines').split(',').map(Number))" in js
    assert "amber: what the machine is executing" in js
    for said in ("On the machine: the animation executes this block", "On the machine: this page executes ",
                 "On the machine elsewhere in the step: the animation gets there by itself",
                 "Where the step starts: every ion in its trap, before the first instruction."):
        assert said in js, said
    css = (ROOT / "qccd" / "viz" / "js" / "layers.css").read_text(encoding="utf-8")
    assert ".ly-fb.ly-far{" in css and ".ly-fb.ly-part{" in css and "' ly-far'" in js and "' ly-part'" in js


def test_the_logical_circuit_is_lowered_to_the_code(ring):
    """The project lead, 2026-12-10: "QEC protocols just define the code, we should also show the
    logic program lowered to QEC layer, where syndrome extraction / lattice surgery / transversal
    gate are explicit, at this layer.  Just like LogicQ, and when the program flows, the
    corresponding part will be highlighted."  One step of the logical circuit is written out as
    operations on the code, each line led by its kind, the round that ends every instruction
    explicit; and every physical operation of the step belongs to exactly one of its lines."""
    lvl = comp.qec_level(ring.lq, ring.qec)
    low = stack.level(ring)
    text = ["".join(x for _, x in spans) for spans in low["layer"]["lines"]]
    assert len(text) == len(lvl.rows)
    assert text[:8] == ["repeat 100 {", "  transversal h A;", "  extraction syndrome A;", "  transversal h B;",
                        "  extraction syndrome B;", "  transversal cx A, B;", "  extraction syndrome A;",
                        "  extraction syndrome B;"]
    # a small rotation holds its own steps between braces; the round that ends it comes after them
    a = text.index("  star rz(0.02) B {")
    assert [ln.strip().split(" ")[0] for ln in text[a:a + 11]] == ["star", "prepare", "extraction", "rotate", "extraction", "postselect",
                                                                  "transversal", "measure", "retry", "}", "extraction"]
    assert text[a + 6] == "    transversal cx B, B_R;" and text[a + 10] == "  extraction syndrome B;" and text[-1] == "}"
    assert text[a + 3] == "    rotate zrot(-0.424405) B_R;  // 18 rotations" and text[a + 8] == "    retry rz(0.04) B on odd rows of m;"
    assert "  automorphism shift(2, 0) A;" in text
    # no line of the logical circuit writes a round; every instruction of the lowered program ends with one
    assert "syndrome" not in "\n".join(ln for ln in ring.texts["lq"].split("\n") if not ln.lstrip().startswith("//"))
    for k, ins in enumerate(ring.lq.body):
        mine = [lvl.rows[n - 1][2] for n in lvl.of(k)]
        assert mine[0].name == ins.name and mine[0].blocks == ins.blocks and mine[-1].kind == "extraction"
        assert {s.blocks[0] for s in mine if not isinstance(s, str) and s.kind == "extraction" and len(s.lines) == 2
                and s.blocks[0] in ins.blocks} == set(ins.blocks)
    # every physical operation belongs to one line, and that line says what it is
    sc = comp.step_circuit(ring.lowered(), ring.qec)
    assert len(sc.tops) == len(sc.ops) == 34620
    at = [lvl.at[(k, t)] for (k, _), t in zip(sc.owner, sc.tops)]
    kinds = {}
    for n, (gate, _, _) in zip(at, sc.ops):
        kinds.setdefault(lvl.rows[n - 1][2].kind, set()).add(gate)
    assert kinds["transversal"] == {"cx", "h", "s", "sdg"} and kinds["extraction"] == {"reset", "h", "cx", "measure"}
    assert kinds["prepare"] == {"reset", "h"} and kinds["measure"] == {"measure"} and "rz" in kinds["rotate"]
    assert set(kinds) == {"transversal", "extraction", "prepare", "rotate", "measure"}      # a shift is transport: no gate
    assert at == sorted(at)                                    # the step runs down the program, never back
    n = ring.qec.code.n
    assert sum(1 for x in at if x == 2) == n and text[1] == "  transversal h A;"
    # an outline is the protocol's own statements: every operation of the expansion in one step
    for name, blocks, numbers in (("cx", ["A", "B"], []), ("rz", ["B"], [0.02]), ("shift", ["A"], [2, 0]), ("syndrome", ["A"], [])):
        steps = ring.qec.outline(name, blocks, numbers)
        tops = [t for s in steps for t in (s.tops if not s.body else [t for b in s.body for t in b.tops])]
        assert len(tops) == len(set(tops)) and {o.top for o in ring.qec.expand(name, blocks, numbers)} <= set(tops)
    # the page: the program stands over the protocols, linked to the circuit above and the protocols below
    P = stack.payload(ring)
    L = P["layers"][-1]
    assert (L["id"], L["over"], L["title"], L["under"]) == ("low", "qec", "QEC program", "Protocols") and L["checks"] == []
    words = {x for spans in L["lines"] for cls, x in spans if cls and cls not in ("com", "num")}
    assert words >= {"repeat", "transversal", "extraction", "automorphism", "star", "prepare", "rotate", "measure", "postselect",
                     "retry", "cx", "h", "rz", "shift", "syndrome", "zrot"} and words <= set(L["notes"])
    assert {L["notes"][w]["k"] for w in ("transversal", "extraction", "automorphism", "star")} == {"gate", "ec", "move", "rot"}
    cx = next(i for i in ring.lq.body if i.name == "cx")
    assert P["links"]["lq:low"][str(cx.line)][:3] == [6, 7, 8]
    spans = P["protocols"]
    assert P["links"]["low:qec"]["6"] == [spans["cx"][0]] and P["links"]["low:qec"]["7"][1] == spans["syndrome"][0]
    assert spans["cx"][0] < P["links"]["low:qec"]["7"][0] <= spans["cx"][1]            # the call, inside cx's protocol
    assert set(L["end"].values()) == {"syndrome"} and all(text[int(n) - 1].startswith("  extraction ") for n in L["end"])
    assert L["starts"][:3] == [2, 4, 6] and len(L["starts"]) == len(ring.lq.body)
    # on a page whose machine runs the step, every operation has its line of this program
    S = stack.payload(ring, [(g, q, [a] if a is not None else []) for g, q, a in sc.ops], compiled="step", machine="x",
                      step={"registers": [list(r) for r in sc.registers]})["step"]
    assert S["on"] and S["low"] == at
    # a circuit that is not read has no lowered program, and the page is the three texts
    broken = stack.payload(_edited(ring, lq=ring.texts["lq"].replace("cx A, B;", "cx A B;", 1)))
    assert [x["id"] for x in broken["layers"]] == ["ham", "lq", "qec"] and "lq:low" not in broken["links"]


def test_the_qec_program_stands_over_its_protocols_and_follows_the_machine():
    """What the Layers view does with the lowered program: it is a layer drawn in the QEC column
    over the protocols, its lines light with the operations the machine executes, and a click on
    one takes the animation to the first instruction that performs it."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    css = (ROOT / "qccd" / "viz" / "js" / "layers.css").read_text(encoding="utf-8")
    for piece in ("for (const l of S.layers) if (l.over && BY[l.over] && !BY[l.over].over) HOST[l.id] = l.over;",
                  "const COLS = OWN.concat(extra.map((x) => x.id));",
                  "[].concat.apply([], OWN.map((k) => overOf(k).concat([k]))).forEach((k, i) => { ORDER[k] = i; });",
                  "'<div class=\"ly-half ly-half-over\"><div class=\"ly-lines\" data-layer=\"' + h + '\"></div></div>'",
                  "secHead('under-' + k, esc(T.under || L.title), esc(T.under_sub || L.file), 'ly-half')",
                  "(g0.has(ln) ? ' ly-g0' : '')",
                  # the animation's own lines, frame by frame, and the first frame of each
                  "if (STEP.low) c.add(STEP.low[k]);", "FL.push(lq); FQ.push(qec); FW.push(low);",
                  "if (STEP.low && FIRSTLOW[STEP.low[k]] === undefined) FIRSTLOW[STEP.low[k]] = i;",
                  "else if (layer === 'low' && STEP) { if (!toFirst([line], FIRSTLOW, 'low')) toLines(x.lq || []); }",
                  "else if (layer === 'low' && x.lq && x.lq.length) jump(x.lq[0]);",
                  # on a page whose machine runs one round: the rounds that end the block's instructions
                  "function lowOf(lines, only) {",
                  # a text follows the animation when its executing lines change
                  "if (ls.length && chosen.has(colOf(k)) && !SEL && (follow === true || (follow && key !== SEEN[k]))) inView(k, ls[0]);",
                  "if (force || frame !== before) refresh(force ? true : 'moved');"):
        assert piece in js, piece
    assert ".ly-half.ly-half-over{" in css and ".ly-t-name{" in css and ".ly-ln.ly-g0{" in css
    assert ".ly-half.ly-shut{flex:0 0 auto}" in css


def test_error_correction_is_in_every_logical_operation_and_not_in_the_circuit(ring):
    """The project lead, 2026-12-10: "At the logical circuit level you don't need to specify/add
    syndrome measurement, and the syndrome measurement should exist in every logical operation"."""
    q = ring.qec
    # every instruction's protocol ends with a round on each block it acts on, and is checked for it
    ins = q.instructions()
    assert {n: s["correct"] for n, s in ins.items()} == {"cx": ["syndrome"], "h": ["syndrome"], "s": ["syndrome"], "sdg": ["syndrome"],
                                                         "shift": ["syndrome"], "syndrome": [], "rz": ["syndrome"]}
    assert [(n, b) for n, b, _ in q.correction("cx")] == [("syndrome", "A"), ("syndrome", "B")]
    ends = [f for f in ring.qec_findings if f.claim == "it ends with a round of error correction on every block it acts on"]
    assert sorted(f.protocol for f in ends) == ["cx", "h", "rz", "s", "sdg", "shift"] and all(f.ok for f in ends)
    # the operation alone, and with its round: h is 42 gates, then one syndrome round of the block
    alone, whole, one = q.expand("h", ["A"], correct=False), q.expand("h", ["A"]), q.expand("syndrome", ["A"])
    assert len(alone) == 42 and [o.kind for o in whole] == ["h"] * 42 + [o.kind for o in one]
    # a protocol performed inside another gives its operation: the teleport's cx brings no round of its own
    rz = q.expand("rz", ["A"], [0.02])
    assert sum(1 for o in rz if o.kind == "measure_x") == 3 * sum(1 for o in one if o.kind == "measure_x")      # R twice, A once
    # a protocol that does not end with it is refused, on the protocol
    cut = ring.texts["qec"].replace("    for q in data { h A.q; }\n    syndrome(A);\n", "    for q in data { h A.q; }\n")
    bad = [(layer, how) for layer, _, how in _fails(_edited(ring, qec=cut))]
    assert bad == [("qec", "no round on A: end the protocol with syndrome(A);")]
    half = ring.texts["qec"].replace("    syndrome(A);  syndrome(B);\n", "    syndrome(A);\n")
    assert [how for _, _, how in _fails(_edited(ring, qec=half))] == ["no round on B: end the protocol with syndrome(B);"]
    # the logical circuit does not write it: refused where it is written, and never lowered
    assert "syndrome" not in ring.texts["lq"] and "syndrome" not in stack.read(PUBLISHED[1][1])
    wrote = ring.texts["lq"].replace("    h A;  h B;\n    cx A, B;", "    h A;  h B;\n    syndrome A;\n    cx A, B;", 1)
    st = _edited(ring, lq=wrote)
    assert not st.ok and st.errors[0][0] == "lq" and "error correction, which a logical circuit does not write" in st.errors[0][3]
    assert "syndrome" not in comp.lower(ring.ham, q, comp.head_of(ring.texts["lq"]))


def test_a_column_of_the_layers_is_never_squeezed():
    """A column has a least width, and a row with no room for its columns scrolls sideways.  On
    a design page the panel that holds the view is as wide as the view asks while it shows: the
    width the reader dragged that panel to for a single listing is put aside and given back,
    never obeyed (it left four columns a hundred pixels each, and an edge that did not drag)."""
    js = (ROOT / "qccd" / "viz" / "js" / "layers.js").read_text(encoding="utf-8")
    css = (ROOT / "qccd" / "viz" / "js" / "layers.css").read_text(encoding="utf-8")
    least = re.search(r"\.ly-col\{flex:1 1 0;min-width:(\d+)px", css)
    assert least and int(least.group(1)) >= 160
    assert f"const MIN = {least.group(1)};" in js                       # the drags stop where the styles do
    assert re.search(r"\.ly-cols\{[^}]*overflow-x:auto", css)
    assert re.search(r"\.ly-col>header\{[^}]*overflow:hidden", css)      # a title never runs into the next column
    # the panel's remembered width is put aside while the view holds the panel, and given back
    assert "el.style.removeProperty('width')" in js
    assert "held.el.style.setProperty('width', held.w, held.p)" in js
    # one grip on the panel's edge: the view's, in the place of the panel's own
    assert "el.appendChild(paneEdge)" in js
    assert '.row[data-ly-hold="prog"]>.edgegrip[data-grip="prog"]' in css
    assert '.row[data-ly-hold="dock"]>.edgegrip[data-grip="dock"]' in css


# --------------------------------------------------------------------------- the section's pages

@pytest.fixture(scope="module")
def public():
    return cg.catalogue(private=False)


def test_the_index_is_the_goal_and_the_leaderboards(public):
    body = site.index_body(public)
    assert site.GOAL in body and body.index(site.GOAL) < body.index('class="hs-inst"')
    # no program text on the index: the programs are read on the design page
    assert "<pre" not in body and "hs-card" not in body and "qreg" not in body
    # less to read: the prose outside tables and menus
    prose = re.sub(r"<(pre|table|select|script)\b.*?</\1>", " ", body, flags=re.S)
    words = len(re.sub(r"<[^>]+>", " ", prose).split())
    assert words < 180, words               # 168 today; 287 by this count on the first page


def test_every_link_of_the_index_opens_a_design_page(public):
    """Two kinds of page and no other: the leaderboard, and a co-design's design page."""
    body = site.index_body(public)
    links = re.findall(r'href="([^"#][^"]*)"', body)
    assert links and all(re.fullmatch(site.PUBLIC_DIR + r"/[\w-]+\.studio\.html", l) for l in links), links
    assert {l for l in links} == {f"{site.PUBLIC_DIR}/{j.entry.id}.studio.html" for j in public["entries"]}
    assert not hasattr(site, "entry_body")


def test_a_hamiltonian_is_shown_as_its_program_writes_it(public):
    body = site.index_body(public)
    assert "&Sigma;<sub>&#10216; <i>i</i>,<i>j</i> &#10217;</sub>" in body and "&Delta;" in body
    assert "t = 1, δt = 0.01, order 1" in body


def test_the_section_writes_the_page_checker(tmp_path, monkeypatch, public):
    """build_section puts the worker and the languages' sources beside the pages."""
    monkeypatch.setattr(site, "studio_pages", lambda j, out: [(site._studio(j), "<html><body></body></html>")])
    monkeypatch.setattr(cg, "catalogue", lambda private=True: public)
    written = {}
    site.build_section(tmp_path, lambda rel, page, depth, active, app=False: written.__setitem__(rel, page))
    files = json.loads((tmp_path / "hamsim" / "check" / "lang.json").read_text(encoding="utf-8"))
    assert set(files) == set(web.FILES) and "def check" in files["qccd/hamsim/lang/web.py"]
    worker = (tmp_path / "hamsim" / "check" / "worker.js").read_text(encoding="utf-8")
    assert "../../debug/pyodide/pyodide.esm.js" in worker and "lang.json" in worker
    assert set(written) == {"hamsim/index.html", "hamsim/index.public.html"} | {
        f"hamsim/{site.PUBLIC_DIR}/{j.entry.id}.studio.html" for j in public["entries"]}


def test_the_catalogue_judges_an_entry_from_its_texts(public):
    j = public["entries"][0]
    by = {}
    for c in j.checks:
        by.setdefault(c.layer, []).append(c)
    assert len(by["L3 code"]) >= 26 and len(by["L2 logical program"]) >= 6
    assert j.number("instr_step").value == 44
    # the ring entry's machine runs one whole step: the circuit it compiled is the step of these texts
    assert j.entry.runs == "step" and "L4 syndrome circuit" not in by
    assert any("operation by operation" in c.claim and c.ok for c in by["L4 step circuit"])
    assert j.number("cx_step").value == 23856 and "helper" in j.number("cx_step").how
    # the torus entry's is a round of one block: the protocol's circuit, and the count through the protocols
    t = public["entries"][1]
    assert t.entry.runs == "round" and any("operation by operation" in c.claim for c in t.checks if c.layer == "L4 syndrome circuit")
    assert t.number("cx_step").value > 23856


def test_a_whole_step_on_a_machine_is_judged_from_its_record(public, monkeypatch):
    """The ring entry: its record is one whole Trotter step on one ring, every rule of the ring's
    family holds, every operation is in the programme in the circuit's order, and the numbers are
    the step's own -- none composed from a block's round."""
    from qccd.hamsim import machine as mc
    j = public["entries"][0]
    rec = mc.record(j.entry.machine[1], private=False)
    assert rec["what"] == "step" and rec["point"] == "cyclone126_n2" and rec["ions"] == 252 and rec["ions_still"] == 126
    assert rec["rules"] == 29 and rec["rules_failed"] == [] and rec["witness_problems"] == 0 and rec["order_violations"] == 0
    assert rec["circuit_ops"] == 34620 and rec["rounds"] == 68
    # a trap for every ion that turns, one still and one turning ion in every trap
    plan = rec["plan"]
    assert plan["x"] == 126 and plan["capacity"] == 2 and sum(len(v) for v in plan["place"].values()) == 252
    l5 = [c for c in j.checks if c.layer == "L5 machine"]
    assert len(l5) == 2 and all(c.ok for c in l5) and "circuit's order" in l5[1].claim
    assert j.number("t_step").value == rec["T_ms"] / 1000.0 and j.number("t_step").kind == "concrete"
    assert j.number("t_run").kind == "composed" and j.number("t_run").value == rec["T_ms"] / 1000.0 * 100 / 3600.0
    assert j.number("ions").value == 252 and j.number("ions").kind == "concrete"
    assert j.number("instructions").value == rec["instructions"] and j.number("rounds_step").value == 68
    assert j.number("t_round") is None
    # the texts changed since the compile: the entry is refused, not shown with the old machine's numbers
    inst = j.instance
    other = cg.stack_of(j.entry, inst)
    edited = stack.load(other.ham_file, other.lq_file, other.qec_file,
                        texts={**other.texts, "qec": other.texts["qec"].replace("zrot(phi) R.(b, i, 5), R.(b, i, 6);", "zrot(phi) R.(b, i, 6), R.(b, i, 5);")})
    monkeypatch.setattr(cg, "stack_of", lambda e, i: edited if e.id == j.entry.id else other)
    checks, _ = cg.judge(j.entry, inst)
    assert [c.layer for c in checks if not c.ok] == ["L4 step circuit"]
    # a record without the order check is not taken on trust
    monkeypatch.undo()
    monkeypatch.setattr(mc, "record", lambda name, private: {k: v for k, v in rec.items() if k != "order_violations"})
    checks, _ = cg.judge(j.entry, inst)
    assert [c.layer for c in checks if not c.ok] == ["L5 machine"]


# --------------------------------------------------------------------------- one whole step on a machine

@pytest.fixture(scope="module")
def step_of_ring(ring):
    from qccd.hamsim import step
    low = ring.lowered()
    wires = comp.step_wires(low, ring.qec)
    return wires, comp.step_circuit(low, ring.qec, step.order(wires))


def test_a_step_is_written_as_the_circuit_a_machine_compiles(ring, step_of_ring):
    """Every instruction of the step with the round that ends it, one statement a line, in the
    gates a router reads: the rotations' own gates are in it, not only a round of one block."""
    from qccd.compile import c2lr_router
    wires, sc = step_of_ring
    count = {}
    for g, _, _ in sc.ops:
        count[g] = count.get(g, 0) + 1
    assert count == {"cx": 23856, "h": 3888, "reset": 3216, "measure": 3216, "s": 168, "sdg": 168, "rz": 108}
    assert sum(s for _, s in sc.registers) == 252 and len(sc.registers) == 9
    # the router reads the text to the same operations, angles included
    n, ops = c2lr_router.parse_qasm(sc.qasm, rz=True)
    assert n == 252 and [(o.name, o.qubits) for o in ops] == [(g, q) for g, q, _ in sc.ops]
    assert all(o.params == ((a,) if a is not None else ()) for o, (_, _, a) in zip(ops, sc.ops))
    # STAR turns the logical angle 0.02 into one small physical angle, the same on every group
    angles = {a for g, _, a in sc.ops if g == "rz"}
    assert len(angles) == 1 and all(a is not None and a != 0 for a in angles)
    # an operation belongs to one instruction of the body, in order, and to lines of the protocols
    body = ring.lq.body
    assert [k for k, _ in sc.owner] == sorted(k for k, _ in sc.owner) and {k for k, _ in sc.owner} == set(range(len(body)))
    assert all(ls for _, ls in sc.owner)
    # the gates between the two blocks, and between a block and STAR's resource block, are there
    reg = [r for r, s in sc.registers for _ in range(s)]
    pairs = {(reg[q[0]], reg[q[1]]) for g, q, _ in sc.ops if g == "cx"}
    assert ("A", "B") in pairs and any({"B", "B_R"} == set(p) for p in pairs)
    # no two qubits of one register gate each other: on a ring a block moves, or stands, as a whole
    assert not any(a == b for a, b in pairs)
    # a shift is transport: no statement, and the gates after it name the ions that moved
    assert "transport" in sc.qasm and not any(g == "shift" for g, _, _ in sc.ops)


def test_a_small_rotation_goes_through_one_of_the_blocks_ancillas(step_of_ring):
    """STAR's Z-product rotations: the helper is reset, takes a cx from each qubit of the product,
    is turned by the angle and read in the X basis.  That is the rotation, up to a Z on every
    qubit of the product when it reads 1 (kept in the Pauli frame)."""
    import numpy as np
    _, sc = step_of_ring
    reg = [r for r, s in sc.registers for _ in range(s)]
    assert len(sc.helpers) == 18 and sorted(len(v) for v in sc.helpers.values()) == [2] * 12 + [3] * 6
    assert {reg[h] for h in sc.helpers} == {"B_R_X"} and {reg[q] for v in sc.helpers.values() for q in v} == {"B_R"}
    assert sorted(q for v in sc.helpers.values() for q in v) == [i for i, r in enumerate(reg) if r == "B_R"]
    # in the circuit: reset h; cx q, h for each q in order; rz(angle) h; h h; measure h -- six times a helper
    h, members = next((h, v) for h, v in sorted(sc.helpers.items()) if len(v) == 3)
    seen = [(g, q) for g, q, _ in sc.ops if h in q]
    at = [i for i, (g, q) in enumerate(seen) if g == "rz"]
    assert len(at) == 6
    for i in at:
        assert seen[i - 4:i + 3] == [("reset", (h,))] + [("cx", (q, h)) for q in members] + [("rz", (h,)), ("h", (h,)), ("measure", (h,))]
    # and by the numbers, on three qubits and a helper (the helper is the last qubit)
    theta = next(a for g, _, a in sc.ops if g == "rz")
    rng = np.random.default_rng(7)
    psi = rng.normal(size=8) + 1j * rng.normal(size=8)
    psi /= np.linalg.norm(psi)
    parity = np.array([bin(k).count("1") % 2 for k in range(8)])
    want = np.exp(-1j * theta / 2 * (1 - 2 * parity)) * psi            # exp(-i theta/2 ZZZ)
    state = np.zeros((8, 2), dtype=complex)
    state[np.arange(8), parity] = psi                                   # helper reset, then the three cx
    state = state * np.exp(-1j * theta / 2 * np.array([1, -1]))        # rz(theta) on the helper
    for m in (0, 1):                                                    # read in the X basis
        got = (state[:, 0] + (1 - 2 * m) * state[:, 1]) / np.sqrt(2)
        got = got / np.linalg.norm(got) * ((1 - 2 * parity) ** m)       # reading 1: a Z on each of the three
        assert abs(abs(np.vdot(want, got)) - 1) < 1e-12, m


def test_the_steps_registers_take_their_roles_on_the_ring(ring, step_of_ring):
    """The shifted block turns with the ring, the other stands still; ancillas and STAR's block
    are the other kind than their block; every trap holds one still and one turning ion: a trap
    for every ion that turns (Y6), the same number of ions in every trap (Y5)."""
    from qccd.compile.cyclone_router import plan_times
    from qccd.compile.c2lr_router import SourceOp
    from qccd.hamsim import step
    wires, sc = step_of_ring
    role = step.roles(wires)
    assert role == {"A": "turns", "B": "still", "A_X": "still", "A_Z": "still", "B_X": "turns", "B_Z": "turns",
                    "B_R": "turns", "B_R_X": "still", "B_R_Z": "still"}
    assert [r for r, _ in sc.registers] == step.order(wires)
    assert [role[r] for r, _ in sc.registers] == ["still"] * 5 + ["turns"] * 4
    plan = step.initial(ring.qec.code, sc, 126)
    assert plan.x == 126 and plan.capacity == 2
    for kind in ("still", "turns"):
        load = [0] * 126
        for r, _ in sc.registers:
            if role[r] == kind:
                for t in plan.place[r]:
                    load[t] += 1
        assert load == [1] * 126, (kind, load)
    # the two blocks start in the same traps, a third of the ring between a block's rows
    assert plan.place["A"] == plan.place["B"]
    code = ring.qec.code
    assert all((plan.place["A"][code.index(b, i + 1, j)] - plan.place["A"][code.index(b, i, j)]) % 126 == 42
               for b in (0, 1) for i in range(3) for j in range(7))
    pl, n_still = plan.router_plan(sc)
    assert n_still == 126 and sorted(pl.data) == list(range(126)) and sorted(pl.start) == list(range(126, 252))
    # a rotation's qubits start just behind their helper and pass it one after another, in order
    for h, members in sc.helpers.items():
        behind = [(pl.data[h] - pl.start[q]) % 126 for q in members]
        assert behind == sorted(behind) and 0 < behind[0] and behind[-1] <= 5, behind
    # the ring's compiler takes the plan: every gate is between a still ion and a turning one that meet
    times = plan_times([SourceOp(i, g, q, 0) for i, (g, q, _) in enumerate(sc.ops)], pl)
    assert len(times) == len(sc.ops) and max(times) == step.steps(sc, plan)
    # with a shift a third of a turn: the transversal layer after it is one step when the ring is aligned
    assert step.RingPlan.from_json(json.loads(json.dumps(plan.to_json()))).place == plan.place
    with pytest.raises(step.CannotPlace, match="Y6"):
        step.initial(code, sc, 42)                  # three turning ions a trap: not this machine
    with pytest.raises(step.CannotPlace):
        step.initial(code, sc, 128)
    # the search keeps every trap's count and never takes more steps
    better = step.anneal(code, sc, plan, iters=40, upto=4000, seed=1)
    assert step.steps(sc, better, 4000) <= step.steps(sc, plan, 4000)
    for kind in ("still", "turns"):
        assert sorted(t for r, _ in sc.registers if role[r] == kind for t in better.place[r]) == list(range(126))


@pytest.fixture(scope="module")
def ring8(tmp_path_factory):
    """A small circuit with a rotation compiled on a ring of eight traps, from a placement of the
    caller's: (work folder, circuit, placement)."""
    from qccd.compile import cyclone_router
    from qccd.hamsim import machine as mc
    work = tmp_path_factory.mktemp("ring8")
    sweep, _ = mc._goal3()
    pt = mc.step_point(8, 2)
    arch_p = work / "device.arch.json"
    arch_p.write_text(json.dumps(sweep.device_doc(pt, None)), encoding="utf-8")
    lines = ["OPENQASM 2.0;", 'include "qelib1.inc";', "qreg s[8];", "qreg t[8];", "creg c[8];"]
    lines += [f"h t[{i}];" for i in range(8)] + [f"cx t[{i}], s[{i}];" for i in range(8)]
    lines += [f"rz(0.125) s[{i}];" for i in range(8)] + [f"cx t[{i}], s[{(i + 3) % 8}];" for i in range(8)]
    lines += [f"measure s[{i}] -> c[{i}];" for i in range(8)]
    qasm = "\n".join(lines) + "\n"
    plan = cyclone_router.Plan(8, {i: (5 * i) % 8 for i in range(8)}, {8 + i: (5 * i) % 8 for i in range(8)})
    cyclone_router.compile_with_router(qasm, arch_p, work, n_data=8, table=mc.TABLE, plan=plan)
    return work, qasm, plan


def test_the_parts_of_a_step_replay_as_the_step_does(ring8):
    """A step is cut where every ion is cooled; each part is a programme of its own that starts
    with every ion in the trap, and at the place in its chain, where the part before ends -- so
    the parts' times add up to the step's, and no instruction is left out or shown twice."""
    from qccd.hamsim import machine as mc
    from qccd.ruleset import legacy_config
    from qccd.verify import verify
    work = ring8[0]
    arch, prog, _, model, rs, _, _ = mc._judged(work, "Cyclone")
    replayed = lambda p: verify(p, arch, model, check_metrics=False, rule_config=legacy_config(rs) or None).result
    ins = prog.instructions
    cools = [n for n, i in enumerate(ins) if i.type == "cool" and i.broadcast and not i.ions]
    size = max(b - a for a, b in zip([0] + cools, cools + [len(ins)]))        # the longest stretch between two coolings
    parts = mc.step_parts(prog, size)
    assert len(parts) >= 2 and parts[0][0] == 0 and parts[-1][1] == len(ins)
    assert all(a[1] == b[0] for a, b in zip(parts, parts[1:])) and all(b - a <= size for a, b in parts)
    assert all(ins[a].type == "cool" and ins[a].broadcast and not ins[a].ions for a, _ in parts[1:])
    total, ended = 0.0, None
    for (a, b), sub in zip(parts, mc.part_programmes(prog, arch, parts)):
        assert [i.id for i in sub.instructions[1 if a else 0:]] == [i.id for i in ins[a:b]]
        assert sub.instructions[0].type == "init"
        starts = {}
        for ion, trap in sub.instructions[0].placement.items():
            starts.setdefault(trap, []).append(ion)
        assert ended is None or starts == ended
        r = replayed(sub)
        ended = {s: list(c) for s, c in r.final_chains.items() if c}
        total += r.total_us
    whole = replayed(prog)
    assert abs(total - whole.total_us) <= 1e-9 * whole.total_us
    assert sub.instructions[0].placement != ins[0].placement          # the ring had turned by the last cut
    assert ended == {s: list(c) for s, c in whole.final_chains.items() if c}
    assert mc.step_parts(prog, len(ins)) == [(0, len(ins))]
    with pytest.raises(ValueError):
        mc.step_parts(prog, 1)


def test_the_ring_compiler_takes_a_placement_and_a_small_rotation(ring8, tmp_path):
    """What a step's compile asks of the Cyclone router, on a ring of eight traps: the caller's
    placement is the one compiled, `rz(angle)` is one frame change by that angle, every rule of
    the family holds, and the programme keeps the circuit's order."""
    from qccd.compile import cyclone_router
    from qccd.compile.c2lr_router import Refused
    from qccd.hamsim import machine as mc
    from qccd.ir.tsir import TSIR
    work, qasm, plan = ring8
    arch_p = work / "device.arch.json"
    res = mc.measure(work, "Cyclone")
    assert res["rules"] == 29 and res["rules_failed"] == []
    assert mc.against_circuit(work) == {"witness_problems": 0, "order_violations": 0}
    prog = TSIR.load(str(work / "prog.cooled.tsir.json"))
    turns = [p for i in prog.instructions if i.gate == "VZ" for p in i.params if len(p) == 1 and abs(p[0] - 0.125) < 1e-12]
    assert len(turns) == 8
    # the placement is the caller's: the first cx layer needs no turn, the second seven steps of the ring
    # (qubit i stands, or starts, in trap 5 i: its second partner is 15 = 7 traps ahead)
    cert = json.loads((work / "prog.qcert.json").read_text(encoding="utf-8"))
    from qccd.compile.c2lr_router import parse_qasm
    times = cyclone_router.plan_times(parse_qasm(qasm, rz=True)[1], plan)
    assert max(times) == 7 and times[8] == 0 and len(cert["circuit_ops"]) == len(times)
    with pytest.raises(Refused):
        cyclone_router.compile_with_router(qasm, arch_p, tmp_path / "bad", n_data=8, table=mc.TABLE,
                                           plan=cyclone_router.Plan(8, {i: i for i in range(7)}, {8 + i: i for i in range(8)}))


def test_a_page_links_its_step_to_the_logical_circuit_and_the_protocols(ring, step_of_ring):
    """A design page that animates a whole step: every operation of the compiled circuit knows its
    line of the logical circuit and its lines of the protocols, and edited texts lose the link."""
    _, sc = step_of_ring
    circuit = [(g, q, [a] if a is not None else []) for g, q, a in sc.ops]
    registers = [[r, s] for r, s in sc.registers]
    L = stack.step_links(ring, circuit, registers)
    assert L["on"] and L["ops"] == len(sc.ops) == len(L["lq"]) == len(L["set"])
    lines = sorted({i.line for i in ring.lq.body})
    assert sorted(set(L["lq"])) == lines and L["lq"] == sorted(L["lq"])
    assert all(0 <= k < len(L["sets"]) for k in L["set"]) and all(L["sets"])
    P = stack.payload(ring, circuit, op_ids=list(range(len(circuit))), compiled="step", step={"registers": registers})
    assert P["step"]["on"] and P["step"]["registers"] == registers
    lq = next(x for x in P["layers"] if x["id"] == "lq")
    assert any("compiled from one step" in c["claim"] and c["ok"] for c in lq["checks"])
    # another angle is another circuit: the texts are still checked, the animation is not theirs
    other = stack.load(PUBLISHED[0][0], PUBLISHED[0][1], PUBLISHED[0][2],
                       texts={**ring.texts, "ham": ring.texts["ham"].replace("0.01", "0.02")})
    if other.ok:
        off = stack.step_links(other, circuit, registers)
        assert not off["on"] and off["why"]
    assert not stack.step_links(ring, circuit[:-1], registers)["on"]
    assert not stack.step_links(ring, circuit, registers[::-1])["on"]
    # the page checker takes the same request
    ans = json.loads(web.check(json.dumps({"texts": ring.texts, "circuit": [[g, list(q), p] for g, q, p in circuit],
                     "op_ids": list(range(len(circuit))), "compiled": "step", "step": {"registers": registers}})))
    assert ans["step"]["on"] and ans["ok"]


def test_the_command_line_checks_and_refuses(tmp_path, capsys):
    from qccd.hamsim.__main__ import main
    assert main(["check", *PUBLISHED[0]]) == 0
    assert "23,604 physical CNOTs" in capsys.readouterr().out
    bad = tmp_path / "bad.lq"
    bad.write_text(stack.read(PUBLISHED[0][1]).replace("rz(0.02) B;", "rz(0.05) B;", 1), encoding="utf-8")
    assert main(["check", PUBLISHED[0][0], str(bad), PUBLISHED[0][2]]) == 1
    assert "FAIL line 15" in capsys.readouterr().out
    out = tmp_path / "again.lq"
    assert main(["lower", *PUBLISHED[0], "-o", str(out)]) == 0
    assert out.read_text(encoding="utf-8") == stack.read(PUBLISHED[0][1])
    assert main(["gates", *PUBLISHED[0], "-o", str(tmp_path / "step.qasm")]) == 0
    gates = (tmp_path / "step.qasm").read_text(encoding="utf-8").splitlines()
    assert sum(g.startswith("cx ") for g in gates) == 23604


def test_a_page_of_a_programme_that_swaps_checks_its_swap_heat(ring8):
    """The page replays its frames and compares each ion's heat with the checker's.  A ring that
    turns a chain's end outward heats by swapping, and the page counts that heat: the comparison
    covers it, or every such page says its self-check failed over a replay that agrees."""
    from qccd.hamsim import machine as mc
    from qccd.viz.render import build_view_model
    arch, prog, _, model, _, _, report = mc._judged(ring8[0], "Cyclone")
    assert any(i.type == "swap" for i in prog.instructions)
    res = report.result
    view = build_view_model(arch, prog, res, model)
    assert view["checksum_components"] == ["shuttle", "junction", "split_merge", "swap"]
    swapped = {ion for i in prog.instructions if i.type == "swap" for pair in i.pairs for ion in pair}
    assert swapped and all(view["checksum"][ion] >= res.per_ion_quanta[ion]["swap"] > 0 for ion in swapped)
