import json
from zipfile import ZipFile

from qccd.distributed.admission import verification_session
from qccd.distributed.circuit import source_gates
from qccd.distributed.library_codesign import circuit_library, verify_portfolio
from qccd.site.distributed_partial import ASSETS, BOUND_NS, FIRMWARE, SOURCE


def read_library(name):
    with ZipFile(ASSETS / name) as archive:
        return json.loads(archive.read("sequence.json"))


def test_product_search_matches_exhaustive_optimum_then_extends_the_circuit():
    # The same triangle supports a direct CNOT and a four-CNOT relay. Retain all
    # signed feedback arms of the three participating native instructions.
    native = read_library("toffoli-triangle.zip")
    keep = []
    edges = {(0, 1), (1, 2), (0, 2)}
    for i, bank in enumerate(native["banks"]):
        run = bank[0]["circuit"]
        _, word = source_gates(run.get("routing", run)["source"])
        if len(word) == 1 and word[0]["name"] == "CX" and tuple(word[0]["wires"]) in edges:
            keep.append(i)
    assert len(keep) == 3
    native = {**native, **{k: [native[k][i] for i in keep] for k in ("banks", "controllers")}}
    partial = read_library(FIRMWARE)

    def request(n):
        source = SOURCE.read_text() + "cx q[0],q[2];\n" * (n - 1)
        return {"source": source, "libraries": [circuit_library(source, lib) for lib in (partial, native)],
                "bellBoundNs": BOUND_NS}

    with verification_session():
        small = request(2)
        old = verify_portfolio(dict(small, format="qccd.native-route-portfolio.v1"))
        new = verify_portfolio(dict(small, format="qccd.product-portfolio.v1"))
        large = verify_portfolio(dict(request(32), format="qccd.product-portfolio.v1"))
    assert [r["viableExpansions"] for r in old["programs"]] == [1, 4]
    assert old["selected"] == new["selected"] == large["selected"] == 1
    assert new["completenessTheorem"] == "QCCD.Distributed.ProductPortfolio.compile_iff"
    for ref, short, long in zip(old["programs"], new["programs"], large["programs"], strict=True):
        assert (ref["order"], ref["worstNs"]) == (short["order"], short["worstNs"])
        assert long["order"] == short["order"] * 16
        assert long["worstNs"] == 16 * short["worstNs"]
        assert 0 < short["productStates"] < long["productStates"] < 10_000


def test_product_search_rejects_an_unreachable_gate_and_joins_a_fused_block():
    machine = read_library("bell-on-reserved-line.zip")
    source = machine["source"]

    def run(word):
        library = circuit_library(word, machine)
        library["routes"] = [r for r in library["routes"] if len(source_gates(r["routing"]["source"])[1]) == 1]
        return verify_portfolio({"format": "qccd.product-portfolio.v1", "source": word,
                                 "bellBoundNs": BOUND_NS, "libraries": [library]})

    with verification_session():
        bell = run(source)
        absent = run("qreg q[2]; t q[0];")
    assert bell["programs"][0]["order"] == [0]
    assert bell["programs"][0]["routedGates"] == 2
    assert absent["selected"] is None and absent["theorem"].endswith("ProductPortfolio.unavailable_iff")
    assert absent["programs"][0]["productStates"] > 0
