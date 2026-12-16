"""The Break Crypto catalogue: schemes, keys, and the rows of each key's leaderboard.

A **scheme** is a family of public-key encryption (RSA, elliptic curves, Bitcoin's signatures,
learning with errors).  A **key** fixes the scheme's size: the thing an attack has to break.  A
**row** of a key's leaderboard is one answer to "how long, on what":

    compiled    a co-design made here: the attack's program lowered to a QCCD machine and checked.
                Its numbers come from a record (`points/<id>.json`) written from the build it
                names.  The compiler those builds came from and the pages that played them were
                removed on 2026-12-16 (the attacks are to be compiled again from scratch): a
                compiled row is the record of its last build and opens no page (`RETIRED`).
    projected   no program compiled yet: a published gate count run at the rate a machine compiled
                here consumes magic states, and only on a machine with a home for every logical
                qubit the count needs.  Every number of the row is composed or quoted.
    published   an estimate for other hardware, quoted with its source, for scale.

Every number is tagged with its kind, as on the Hamiltonian Simulation page --

    concrete   read from a compiled, checked build
    composed   computed from concrete and quoted numbers by the formula the number states
    quoted     a published figure, with its source

Times are kept in seconds and ion counts as integers; a number may say how it is printed.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, replace
from pathlib import Path

HERE = Path(__file__).resolve().parent
POINTS = HERE / "points"
KINDS = ("concrete", "composed", "quoted")
ROW_KINDS = ("compiled", "projected", "published")
YEAR_S = 365.25 * 86400
#: what the page says about its compiled rows while no compiler stands behind them
RETIRED = ("The compiled rows are the records of builds made up to December 2026. The pages that played "
           "them on their machines were removed on 16 December 2026, and the attacks are being compiled "
           "again from scratch: until then a compiled or projected row opens no page.")
#: Bitcoin's target time between blocks: what an attack on a transaction in flight has to beat
BLOCK_S = 600


# --------------------------------------------------------------------------- the data

@dataclass(frozen=True)
class Scheme:
    id: str
    title: str
    problem: str                    # the hard problem, in a few words
    attack: str                     # the quantum algorithm that solves it, or that none is known
    about: str
    future: bool = False            # shown as what comes next: no key, no leaderboard yet


@dataclass(frozen=True)
class Key:
    id: str
    scheme: str
    title: str
    statement: str                  # the problem as mathematics (HTML)
    facts: tuple[str, ...]          # chips (HTML)
    about: str
    open: str = ""                  # what is missing, said on the card, when no row is compiled


@dataclass
class Number:
    id: str
    title: str
    value: float | int | str | None
    kind: str                       # concrete | composed | quoted
    better: str | None = None       # "low" | "high" | None (not a ranking column)
    how: str = ""                   # the formula or the source
    shown: str = ""                 # how it is printed, when not the plain value

    def __post_init__(self):
        if self.kind not in KINDS:
            raise ValueError(f"{self.id}: kind {self.kind!r} is not one of {KINDS}")


@dataclass
class Row:
    id: str
    key: str
    kind: str                       # compiled | projected | published
    title: str
    by: str                         # the line under the title: code, machine, source
    page: str                       # published: the paper; compiled and projected: none (`RETIRED`)
    numbers: list[Number] = field(default_factory=list)
    checks: str = ""                # what was checked, for a compiled row
    hardware: str = "QCCD"

    def __post_init__(self):
        if self.kind not in ROW_KINDS:
            raise ValueError(f"{self.id}: kind {self.kind!r} is not one of {ROW_KINDS}")

    def number(self, nid: str) -> Number | None:
        return next((n for n in self.numbers if n.id == nid), None)


SCHEMES = [
    Scheme("rsa", "RSA", "factoring an integer", "Shor's algorithm (period finding)",
           "The public key is a product of two primes, N = p × q; whoever factors N reads every message. "
           "Shor's algorithm finds the factors in polynomial time."),
    Scheme("ecc", "Elliptic curves", "a discrete logarithm on an elliptic curve",
           "Shor's algorithm (discrete logarithm)",
           "The public key is a point Q = k·G on a curve; the private key is the number k. Shor's algorithm "
           "for discrete logarithms finds k. The keys are short, so the attack needs fewer gates than RSA's."),
    Scheme("bitcoin", "Bitcoin", "the private key behind a public key on secp256k1",
           "Shor's algorithm (discrete logarithm), against the network's clock",
           "A coin is spent by an ECDSA signature on the curve secp256k1. A key whose public key is already "
           "on the chain can be attacked at rest, with no deadline; a key first shown when it spends must be "
           "broken before the transaction is confirmed, about ten minutes."),
    Scheme("lwe", "Learning with errors", "finding a short vector in a lattice",
           "no polynomial-time quantum algorithm is known",
           "ML-KEM (Kyber) and its relatives hide a secret behind noisy linear equations. No quantum "
           "algorithm is known that breaks them in polynomial time, so there is no attack program to "
           "compile yet. When one is written, it is lowered and judged here as the others are.",
           future=True),
]

KEYS = [
    Key("rsa-2048", "rsa", "RSA-2048",
        "N = p × q, &nbsp; N of 2,048 bits &nbsp;→&nbsp; find p and q",
        ("<b>2,048</b>-bit modulus", "algorithm: Gidney 2025, as FormalRV writes it",
         "<b>21,640</b> primes of residue arithmetic", "surface code, <b>d = 11</b>"),
        "The key size in use today. The program is Gidney's 2025 factoring algorithm in FormalRV's listing; "
        "every prime of its residue arithmetic has the same schedule, so one prime is scheduled and checked "
        "whole and the run is that prime 21,640 times."),
    Key("factor-15", "rsa", "Factoring 15",
        "N = 15 = 3 × 5 &nbsp;→&nbsp; the order of 7 mod 15",
        ("<b>4</b>-bit modulus", "<b>15</b> T states", "surface code, <b>d = 3</b>"),
        "The smallest RSA-shaped modulus. Small enough that every layer is checked, including what the "
        "program computes: its results with their probabilities and, result by result, its state."),
    Key("shor-witness", "rsa", "FormalRV's Shor program, unmodified, at its witness N = 3",
        "N = 3, a = 2 &nbsp;→&nbsp; the order of 2 mod 3",
        ("the general program, <b>not specialised</b>", "<b>32</b> memories", "surface code, <b>d = 3</b>"),
        "The same text that scales to any N, run at the size FormalRV proves it for. Too large to unroll: "
        "every gate is scheduled once per context in which it is called, and checked view by view."),
    Key("p-256", "ecc", "NIST P-256",
        "Q = k·G on a 256-bit prime curve &nbsp;→&nbsp; find k",
        ("<b>256</b>-bit prime field", "TLS, passkeys, signed software"),
        "A NIST curve in wide use: TLS certificates, passkeys, code signing.",
        open="Open: no elliptic-curve program has been compiled here yet. The published circuits need "
             "{lo:,} to {hi:,} logical qubits, more than the {homes:,} homes of the largest machine laid "
             "out on this site, so no row is projected either."),
    Key("secp256k1", "bitcoin", "A Bitcoin key (ECDSA on secp256k1)",
        "Q = k·G on secp256k1 &nbsp;→&nbsp; find k, before the coins move",
        ("<b>256</b>-bit prime field", "a block about every <b>10 minutes</b>",
         "at rest: no deadline", "on spend: one block"),
        "Two attacks. At rest: the public key is already on the chain (early pay-to-public-key outputs, "
        "reused addresses, Taproot), and the attacker has as long as the coins sit. On spend: the public "
        "key appears with the transaction, and the attack must finish before a block confirms it.",
        open="Open: no elliptic-curve program has been compiled here yet. The QCCD rows below are "
             "projections, marked so; the first compiled co-design replaces them."),
]


# --------------------------------------------------------------------------- printing

def fmt_time(s: float) -> str:
    """A time in the unit a reader thinks of it in."""
    if s < 1:
        return f"{s * 1000:.1f} ms"
    if s < 120:
        return f"{s:.2f} s"
    if s < 7200:
        return f"{s / 60:.1f} min"
    if s < 2 * 86400:
        return f"{s / 3600:.2f} h"
    if s < YEAR_S:
        return f"{s / 86400:.1f} days"
    return f"{s / YEAR_S:.2f} years"


def fmt_count(v: float) -> str:
    if v >= 1e9:
        return f"{v / 1e9:.2f} billion"
    if v >= 1e7:
        return f"{v / 1e6:.1f} million"
    return f"{int(round(v)):,}"


# --------------------------------------------------------------------------- the records

def record(rid: str) -> dict:
    return json.loads((POINTS / f"{rid}.json").read_text(encoding="utf-8"))


#: one run of Gidney's program does not always return the factors: the paper counts the runs a
#: key is expected to take (its cost table is per factoring, at n = 2048)
RSA2048_RUNS = 9.2
RSA2048_RUNS_CITE = "Gidney 2025, arXiv:2505.15917"
TOFFOLI = "Toffoli gates, one run"


def _rsa_numbers(rec: dict) -> list[Number]:
    """A compiled RSA-2048 run's numbers, from its record alone, and the key's expected time: the
    run, times the runs the paper expects."""
    N = []
    prime, primes, rest = rec["prime_s"], rec["primes"], rec.get("rest_s", 0.0)
    total = rec.get("program_s") or primes * prime + rest
    ccz = rec["t_per_prime"] // rec["t_per_ccz"]
    ions = rec["ions"]
    N.append(Number("t_break", "Expected time to break one key", RSA2048_RUNS * total, "composed", "low",
                    f"{RSA2048_RUNS:g} runs expected for one key ({RSA2048_RUNS_CITE}) × {fmt_time(total)} a run; "
                    "the run is scheduled here, the number of runs is the paper's",
                    fmt_time(RSA2048_RUNS * total)))
    N.append(Number("t_run", "One run of the program", total, "composed", "low",
                    (f"the whole program scheduled on one clock, {primes:,} primes and the work around them"
                     if rec.get("program_s") else
                     f"{primes:,} primes × {prime:,.2f} s, every prime the same schedule"
                     + (f", plus {rest / 3600:.2f} h of work done once" if rest else "")),
                    fmt_time(total)))
    N.append(Number("ions", "Physical qubits", ions, "concrete", "low", rec["ions_how"], f"{ions:,} ions"))
    N.append(Number("lq", "Logical qubits", rec["logical_qubits"], "concrete", "low", rec["logical_how"]))
    N.append(Number("runs", "Runs expected for one key", RSA2048_RUNS, "quoted", None,
                    f"{RSA2048_RUNS_CITE}: the expected number of runs at 2,048 bits", f"{RSA2048_RUNS:g}"))
    N.append(Number("toffoli", TOFFOLI, ccz * primes, "concrete", "low",
                    f"one CCZ state a Toffoli gate: {ccz:,} CCZ states a prime ({rec['t_per_prime']:,} T states, "
                    f"{rec['t_per_ccz']} a CCZ) × {primes:,} primes. The paper's 6.5 billion is its expectation over "
                    f"{RSA2048_RUNS:g} runs",
                    fmt_count(ccz * primes)))
    N.append(Number("d", "Code distance", rec["d"], "concrete", None, "the rotated surface code every patch is held in"))
    N.append(Number("t_part", "Largest part scheduled whole", prime, "concrete", "low",
                    f"one prime: {rec['gadgets']:,} gadgets on one clock, every program it places compiled and checked",
                    fmt_time(prime)))
    N.append(Number("rate", "CCZ states a second", ccz / prime, "composed", "high",
                    f"{ccz:,} CCZ states a prime / {prime:,.2f} s", f"{ccz / prime:.3f}"))
    N.append(Number("volume", "Ion-years", ions * total / YEAR_S, "composed", "low",
                    "ions × one run of the program", fmt_count(ions * total / YEAR_S)))
    N.append(Number("factories", "Factories", rec["factories"], "concrete", None, rec["factories_how"]))
    p = rec["programs"]
    N.append(Number("programs", "Programs checked at d = 11", p["pass"], "concrete", None,
                    f"{p['pass']} of {p['compiled']} distinct compiled programs pass every rule" + (f"; {p['note']}" if p.get("note") else ""),
                    f"{p['pass']} of {p['compiled']}"))
    return N


def _run_numbers(rec: dict) -> list[Number]:
    """A small full-stack run's numbers: the whole program on the machine, every layer checked."""
    return [
        Number("t_break", "One run of the program", rec["makespan_s"], "concrete", "low",
               "the whole program's schedule on the machine, every ion moved; the runs a key takes are "
               "not counted at this size", rec["time"]),
        Number("d", "Code distance", rec["d"], "concrete", None, "the distance-3 surface code of the places that correct errors"),
        Number("instructions", "Gadget instructions", rec["instructions"], "concrete", "low",
               "instructions of the machine's places, each realised by a verified hardware program"),
        Number("linked", "QEC statements linked", rec["linked"], "concrete", None,
               f"{rec['linked']:,} of {rec['qec_statements']:,} statements of the QEC program linked to the line they come from",
               f"{rec['linked']:,} of {rec['qec_statements']:,}"),
    ]


def _town_numbers(rec: dict) -> list[Number]:
    """A program written directly as gadget instructions, scheduled on the town and signed off."""
    return [
        Number("t_break", "One run of the program", rec["makespan_s"], "concrete", "low",
               "the whole program's schedule on the town, every ion moved; the runs a key takes are "
               "not counted at this size", rec["time"]),
        Number("d", "Code distance", rec["d"], "concrete", None, "the distance-3 surface code of the places that correct errors"),
        Number("written", "Instructions as written", rec["written"], "concrete", None,
               f"the program's own lines, before its gates expand; {rec['magic']} of them take a magic state"),
        Number("ops", "Gadget operations", rec["ops"], "concrete", "low",
               f"operations of the town's places in the schedule, on {rec['blocks']} blocks", f"{rec['ops']:,}"),
    ]


def _projected(rid: str, key: str, title: str, src: dict, machine: dict) -> Row:
    """A published gate count at a compiled machine's magic-state rate.  Refuses a count whose
    logical qubits the machine has no home for."""
    if src["lq"] > machine["logical_qubits"]:
        raise ValueError(f"{rid}: {src['lq']:,} logical qubits do not fit {machine['logical_qubits']:,} homes")
    ccz = machine["t_per_prime"] // machine["t_per_ccz"]
    rate = ccz / machine["prime_s"]
    t = src["toffoli"] / rate
    how_t = (f"{src['toffoli']:,} Toffoli gates ({src['cite']}) / {rate:.3f} CCZ states a second, the rate "
             f"this machine keeps over a whole RSA-2048 prime, one CCZ state a Toffoli gate. An upper bound "
             f"of the count, so of the time; the count is taken as the whole attack, one run. "
             f"A projection: the elliptic-curve program itself is not compiled.")
    ions = machine["ions"]
    return Row(rid, key, "projected", title,
               f"surface code, d = {machine['d']} · {machine['machine']} · projected from {src['cite']}",
               "",
               [Number("t_break", "Expected time to break one key", t, "composed", "low", how_t, "≤ " + fmt_time(t)),
                Number("ions", "Physical qubits", ions, "composed", "low",
                       f"the machine as built for RSA-2048, unchanged: {machine['logical_qubits']:,} homes for "
                       f"the count's {src['lq']:,} logical qubits", f"{ions:,} ions"),
                Number("lq", "Logical qubits", src["lq"], "quoted", "low", src["cite"], f"≤ {src['lq']:,}"),
                Number("toffoli", TOFFOLI, src["toffoli"], "quoted", "low", src["cite"],
                       "≤ " + fmt_count(src["toffoli"])),
                Number("d", "Code distance", machine["d"], "composed", None,
                       "the RSA-2048 machine's distance, kept: this program has fewer gates to protect"),
                Number("rate", "CCZ states a second", rate, "composed", "high",
                       f"{ccz:,} CCZ states a prime / {machine['prime_s']:,.2f} s", f"{rate:.3f}"),
                Number("blocks", "Bitcoin blocks meanwhile", t / BLOCK_S, "composed", "low",
                       "time to break one key / 10 minutes: an attack on a transaction in flight needs this under 1",
                       fmt_count(t / BLOCK_S)),
                Number("volume", "Ion-years", ions * t / YEAR_S, "composed", "low",
                       "ions × time to break one key", fmt_count(ions * t / YEAR_S))])


def _published(rid: str, key: str, title: str, by: str, url: str, hardware: str, *,
               t: float | None = None, t_shown: str = "", t_how: str = "", qubits: int | None = None,
               q_shown: str = "", lq: int | None = None, lq_shown: str = "", toffoli: int | None = None,
               toffoli_shown: str = "", cite: str = "") -> Row:
    N = []
    if t is not None:
        N.append(Number("t_break", "Time to break one key", t, "quoted", "low", t_how or cite, t_shown or fmt_time(t)))
        if key == "secp256k1":
            N.append(Number("blocks", "Bitcoin blocks meanwhile", t / BLOCK_S, "composed", "low",
                            "the quoted time / 10 minutes", f"≤ {t / BLOCK_S:g}"))
    if qubits is not None:
        N.append(Number("ions", "Physical qubits", qubits, "quoted", "low", cite, q_shown or f"{qubits:,}"))
    if lq is not None:
        N.append(Number("lq", "Logical qubits", lq, "quoted", "low", cite, lq_shown or f"{lq:,}"))
    if toffoli is not None:
        N.append(Number("toffoli", TOFFOLI, toffoli, "quoted", "low", cite, toffoli_shown or fmt_count(toffoli)))
    return Row(rid, key, "published", title, by, url, N, hardware=hardware)


#: published logical counts a projection may be made from
GOOGLE_2026 = "Babbush et al. 2026, arXiv:2603.28846"
COUNTS = {
    "secp256k1-narrow": {"lq": 1200, "toffoli": 90_000_000, "cite": GOOGLE_2026},
    "secp256k1-fast": {"lq": 1450, "toffoli": 70_000_000, "cite": GOOGLE_2026},
}


def rows() -> list[Row]:
    tiles, gid = record("rsa2048-tiles"), record("rsa2048-gidney")
    s15, sfr, town = record("shor15"), record("shor-formalrv"), record("shor15-town")
    out = [
        Row("rsa2048-gidney", "rsa-2048", "compiled", "Gidney's compilation: lattice surgery, cultivation, cold storage",
            f"surface code, d = {gid['d']} · {gid['machine']} · FormalRV's listing as written",
            "", _rsa_numbers(gid), gid["checks"]),
        Row("rsa2048-tiles", "rsa-2048", "compiled", "Our own compilation: 116 distilling factories, laid out for time",
            f"surface code, d = {tiles['d']} · {tiles['machine']} · our floorplan and corridors",
            "", _rsa_numbers(tiles), tiles["checks"]),
        _published("rsa2048-gidney25", "rsa-2048", "Gidney 2025, on a superconducting grid",
                   "surface code, d = 25 · 1 µs cycle, 10 µs reaction, 0.1 % gate error · the paper's estimate",
                   "https://arxiv.org/abs/2505.15917", "superconducting", t=7 * 86400, t_shown="< 1 week",
                   qubits=1_000_000, q_shown="< 1 million", cite="Gidney 2025, arXiv:2505.15917"),
        _published("rsa2048-ge21", "rsa-2048", "Gidney and Ekerå 2021, on a superconducting grid",
                   "surface code · 1 µs cycle, 10 µs reaction, 0.1 % gate error · the paper's estimate",
                   "https://arxiv.org/abs/1905.09749", "superconducting", t=8 * 3600, t_shown="8 h",
                   qubits=20_000_000, q_shown="20 million", cite="Gidney and Ekerå 2021, arXiv:1905.09749"),
        Row("shor15", "factor-15", "compiled", s15["title"],
            f"surface code, d = {s15['d']} · {s15['machine']} · written in FormalRV's language",
            "", _run_numbers(s15), s15["checks"]),
        Row("shor15-town", "factor-15", "compiled", town["title"],
            f"surface code, d = {town['d']} · {town['machine']} · written directly as gadget instructions",
            "", _town_numbers(town), town["checks"]),
        Row("shor-formalrv", "shor-witness", "compiled", sfr["title"],
            f"surface code, d = {sfr['d']} · {sfr['machine']} · FormalRV's own program",
            "", _run_numbers(sfr), sfr["checks"]),
        _published("p256-litinski23", "p-256", "Litinski 2023: 50 million Toffoli gates",
                   "a logical count · no QCCD compilation",
                   "https://arxiv.org/abs/2306.08585", "any", lq=3000, lq_shown="3,000 (memory)", toffoli=50_000_000,
                   cite="Litinski 2023, arXiv:2306.08585"),
        _published("p256-haner20", "p-256", "Häner, Jaques, Naehrig, Roetteler and Soeken 2020: the narrowest circuit",
                   "a logical count · no QCCD compilation",
                   "https://arxiv.org/abs/2001.09580", "any", lq=2124, cite="Häner et al. 2020, arXiv:2001.09580"),
        _published("p256-roetteler17", "p-256", "Roetteler, Naehrig, Svore and Lauter 2017: the first full count",
                   "a logical count · no QCCD compilation",
                   "https://arxiv.org/abs/1706.06752", "any", lq=2330, cite="Roetteler et al. 2017, arXiv:1706.06752"),
    ]
    out += [
        _projected("secp256k1-fast-tiles", "secp256k1", "The 70-million-Toffoli circuit on the RSA-2048 tile machine",
                   COUNTS["secp256k1-fast"], tiles),
        _projected("secp256k1-narrow-tiles", "secp256k1", "The 1,200-qubit circuit on the RSA-2048 tile machine",
                   COUNTS["secp256k1-narrow"], tiles),
        _published("secp256k1-google26", "secp256k1", "Babbush et al. 2026, on a superconducting grid",
                   "surface code · 0.1 % gate error, planar connectivity · the paper's estimate",
                   "https://arxiv.org/abs/2603.28846", "superconducting", t=3600, t_shown="minutes",
                   t_how=GOOGLE_2026 + ': "in minutes"; ranked here as under one hour',
                   qubits=500_000, q_shown="< 500,000", lq=1200, lq_shown="≤ 1,200", toffoli=90_000_000,
                   toffoli_shown="≤ 90.0 million", cite=GOOGLE_2026),
    ]
    return out


def catalogue() -> dict:
    """Everything the page shows: the schemes, each one's keys, each key's rows."""
    rs = rows()
    ids = [r.id for r in rs]
    if len(set(ids)) != len(ids):
        raise ValueError("two rows share an id")
    keys = {k.id for k in KEYS}
    for r in rs:
        if r.key not in keys:
            raise ValueError(f"{r.id}: no key {r.key!r}")
    return {"schemes": SCHEMES, "keys": [_note(k, rs) for k in KEYS], "rows": rs}


def _note(key: Key, rs: list[Row]) -> Key:
    """A key's note with its numbers filled from the rows: what the published circuits need, and
    the homes of the largest machine compiled here."""
    if "{" not in key.open:
        return key
    need = [r.number("lq").value for r in rs if r.key == key.id and r.kind == "published" and r.number("lq")]
    homes = max(r.number("lq").value for r in rs if r.kind == "compiled" and r.number("lq"))
    if not need or min(need) <= homes:
        raise ValueError(f"{key.id}: a published circuit fits {homes:,} homes, so the note is wrong: project the row")
    return replace(key, open=key.open.format(lo=min(need), hi=max(need), homes=homes))


def summary(cat: dict | None = None) -> dict:
    """The page's own headline facts, from the catalogue."""
    cat = cat or catalogue()
    compiled = [r for r in cat["rows"] if r.kind == "compiled"]
    best = min((r for r in compiled if r.key == "rsa-2048"), key=lambda r: r.number("ions").value)
    fast = min((r for r in compiled if r.key == "rsa-2048"), key=lambda r: r.number("t_break").value)
    return {"schemes": len(cat["schemes"]), "open": sum(not s.future for s in cat["schemes"]),
            "keys": len(cat["keys"]), "compiled": len(compiled),
            "projected": sum(r.kind == "projected" for r in cat["rows"]),
            "published": sum(r.kind == "published" for r in cat["rows"]),
            "fewest": best, "fastest": fast}
