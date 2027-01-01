"""The Distributed Computation page: a section for each kind of algorithm, a leaderboard for each circuit.

The page is laid out as Fault-tolerant Hamiltonian Simulation is (`hamsim/site.py`), with its style and
its ranking script.  A board names one design for each circuit it takes; every other design joins the
board of the circuit it runs, whatever its wires are called.  All the numbers of a row are read off the
design's own page, so a board cannot differ from the page it links to.  The build stops at a design one
of whose checks fails, and at a circuit that does not run on two different architectures.
"""
from __future__ import annotations

import html
import json
import re
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
from typing import NamedTuple

TITLE = "Distributed Computation"
GOAL = ("Split one computation over several QCCDs joined by Bell-pair factories, prove that the result is the "
        "circuit's, and finish it as early as possible.")

#: titles of designs whose program carries no name of its own: on the design's page and on its board
NAMES = {
    "alternating-junction-ring": "Five remote CNOTs, T-junction and docked ring",
    "alternating-remote-phase": "Five remote CNOTs, chain and racetrack",
    "bell-east-port": "Bell state, H-tree without its northwest branch",
    "bell-link-chain": "Bell state, chain and racetrack",
    "bell-link-junction": "Bell state, T-junction and docked ring",
    "bell-on-reserved-line": "Bell state, line of three QCCDs with an idle end",
    "bell-on-two-resident-seats": "Bell state inside one chain, no optical link",
    "bell-open-hub": "Bell state, H-tree with every rail",
    "bell-source-windows": "Bell state, chain and racetrack, best choice of gate blocks",
    "bell-with-available-port": "Bell state, chain and docked ring",
    "chain-racetrack-lane-budget": "Remote CNOT, chain and racetrack with three lanes",
    "comb-gate-entry": "Bell state, comb whose data ion starts at the gate",
    "comb-repaired-spine": "Bell state, comb with its spine rail restored",
    "fanout-32-one-port": "32 fan-out rounds, racetrack with one output",
    "fanout-32-two-ports": "32 fan-out rounds, racetrack with two outputs",
    "fanout-independent": "Fan-out, racetrack with two independent lanes",
    "fanout-register-one": "Fan-out, racetrack with one output",
    "fanout-register-two": "Fan-out, racetrack with two outputs",
    "fanout-repeat": "Two fan-out rounds, data ion starts at the gate",
    "fanout-return": "Two fan-out rounds, one Bell pair at a time",
    "fanout-return-parallel": "Two fan-out rounds, two Bell pairs at a time",
    "fanout-shared": "Fan-out, racetrack with two outputs on one lane",
    "five-qccd-two-pairs": "Two entangled pairs on five QCCDs, direct links",
    "parallel-native-sequence": "Two Bell states at once on four QCCDs",
    "phase-ghz3": "GHZ state with a phase on three QCCDs",
    "relay-and-independent-cnot": "A relayed CNOT beside a direct one",
    "repeat-joint-shuttles": "Two GHZ rounds, two data ions returned together",
    "two-hub-signed-ghz": "GHZ tree on figure-eight and comb, with feedback",
    "two-qubit-fourier": "Fourier transform, chain and racetrack",
}

FLOORPLANS = {
    "chain4": "four-site chain", "chain6": "six-site chain", "race8": "eight-site racetrack", "ring6d": "docked ring",
    "grid2x3": "2×3 grid", "T-junction": "T-junction", "three-port-comb": "comb", "Figure-eight": "figure-eight",
    "Offset-double-junction": "double junction", "H-tree": "H-tree", "Three-dock-ring": "three-dock ring",
    "Fishbone": "fishbone", "Delivery-chain": "delivery chain", "Coupled-loops": "coupled loops",
    "Four-way-junction": "four-way junction", "Pentagon": "pentagon", "three-arm-crossbar": "crossbar",
    "ladder7": "seven-column ladder", "dual-loop-hub": "dual loop", "two-rail-ladder": "two-rail ladder",
    "Three-port-bus": "three-port bus",
}


class Board(NamedTuple):
    id: str
    title: str
    says: str                                     # what is computed, in one line of HTML
    designs: tuple                                # one design for each circuit, or (design, what its circuit does)
    same: str = "circuit"                         # what designs with different circuits share: a state, or the operation


class Field(NamedTuple):
    id: str
    title: str
    about: str
    boards: tuple


GHZ = "( |0…0⟩ + |1…1⟩ ) / √2"
FIELDS = (
    Field("hamiltonian-simulation", "Hamiltonian simulation",
          "Interacting spins evolved in time. These designs start from the Hamiltonian: the circuit is compiled too.", (
        Board("ising-square-64", "Ising model, 64 spins on a square lattice", "", ("ising-square-64-h-trees",)),
        Board("ising-chain-64", "Ising chain, 64 spins", "", ("ising-chain-64-racetracks",)),
        Board("heisenberg-chain-32", "Heisenberg chain, 32 spins", "", ("heisenberg-chain-32-racetracks",)),
        Board("ising-6", "Ising model, six spins that all interact", "", ("ising-6",)),
        Board("ising-4", "Ising model, four spins that all interact", "", ("ising-4",)),
        Board("heisenberg-6", "Heisenberg ring, six spins", "", ("heisenberg-ring",)),
    )),
    Field("grover", "Grover search", "An oracle marks one string among many. Each round makes it more likely to be read.", (
        Board("grover-4", "Grover search over 16 strings", "Three rounds, then the marked string 1011 is read with probability 0.96",
              ("grover-1",)),
        Board("grover-2", "Grover search over four strings", "One round, then the marked string 11 is read with certainty",
              ("grover-2-tree-racetrack",)),
    )),
    Field("bernstein-vazirani", "Bernstein–Vazirani", "One question to the oracle reads a hidden string at once.", (
        Board("bv-3", "A hidden string of three bits", "The oracle flips one qubit by the parity of the bits that 111 selects", ("bv-chain",)),
    )),
    Field("fourier", "Fourier transform and Toffoli", "The arithmetic parts of larger algorithms.", (
        Board("toffoli", "Toffoli gate", "|a, b, c⟩ → |a, b, c ⊕ ab⟩",
              (("toffoli-triangle", "every pair linked"), ("toffoli-line", "through the middle unit")), "operation"),
        Board("fourier-2", "Fourier transform of two qubits", "|x⟩ → ½ Σ<sub>y</sub> i<sup>xy</sup> |y⟩", ("two-qubit-fourier",)),
    )),
    Field("ghz", "GHZ states", "One superposition spread over every unit.", (
        Board("ghz-3", "GHZ state of three qubits", GHZ, (("ghz", "CNOTs along a line"), ("fanout-shared", "CNOTs from one qubit")), "state"),
        Board("ghz-4", "GHZ state of four qubits", GHZ, (("star-ghz", "CNOTs from one qubit"), ("ghz-link-repair", "CNOTs along a line")), "state"),
        Board("ghz-5", "GHZ state of five qubits", GHZ, ("ghz-chain6",)),
        Board("ghz-6", "GHZ state of six qubits", GHZ, (("two-hubs-2-2", "CNOTs along a tree"), ("pentagon-5", "CNOTs from one qubit")), "state"),
        Board("ghz-7", "GHZ state of seven qubits", GHZ, ("branching-tree",)),
        Board("ghz-32", "GHZ state of 32 qubits", GHZ, ("ghz32",)),
        Board("ghz-phase", "GHZ state of three qubits with a phase", "( |000⟩ + e<sup>iπ/4</sup> |111⟩ ) / √2", ("phase-ghz3",)),
    )),
    Field("graph-states", "Graph and cluster states", "A qubit in |+⟩ for each corner of a graph, and a CZ for each edge.", (
        Board("cluster-square-64", "Cluster state, 64 qubits on a square lattice", "112 edges, 48 of them between units",
              ("cluster-square-64-h-trees",)),
        Board("graph-square", "Square cluster state", "Four qubits, four edges", ("cluster-chain",)),
        Board("graph-diamond", "Diamond graph state", "Four qubits, five edges", ("diamond-comb-1",)),
        Board("graph-triangle", "Triangle graph state", "Three qubits, three edges", ("triangle-direct",)),
        Board("graph-wheel", "Wheel graph state", "Five qubits, eight edges", ("wheel-mixed",)),
    )),
    Field("parity", "Parity", "The sum of bits held in different units.", (
        Board("parity-5", "Parity of five qubits", "One unit collects the bits of five others", ("parity-accumulator-5",)),
        Board("parity-copies", "Parity of two qubits, written three times", "Two units send their bit to each of three others", ("parity-compact",)),
        Board("parity-phase", "Parity phase, 16 rounds", "H on one qubit, then T on its parity with another",
              (("triangle-parity-phase", "direct link"), ("triangle-parity-phase-relay", "through the docked ring")), "operation"),
    )),
    Field("bell", "Bell states and remote gates", "The smallest distributed programs: one or two Bell pairs do the work.", (
        Board("bell-state", "Bell state", "( |00⟩ + |11⟩ ) / √2", ("bell-link-chain",)),
        Board("remote-cnot", "Remote CNOT", "Control in one unit, target in another", ("remote-cnot",)),
        Board("bell-two", "Two Bell states at once", "Two pairs of qubits that share nothing", ("placement",)),
        Board("cnot-two", "Two CNOTs at once", "Both may need the same factory or the same link", ("factory-deadline",)),
        Board("cnot-t", "Remote CNOT between T and T<sup>†</sup>", "T before it on the control, T<sup>†</sup> and H after it on the target", ("t-link",)),
        Board("pairs-phase", "Two entangled pairs, one with a phase", "( |00⟩ + e<sup>iπ/4</sup> |11⟩ ) / √2 and ( |00⟩ + |11⟩ ) / √2", ("five-qccd-two-pairs",)),
        Board("bell-idle", "Bell state beside idle ions", "The rest of the data waits while two qubits are entangled", ("bell-resident-seats-idle-ion",)),
    )),
    Field("sharing", "Sharing, relaying and ordering", "Circuits that each put one decision of the compiler to the test.", (
        Board("hub-four", "Four CNOTs from one qubit", "One qubit reaches three others, the first of them twice", ("port-earliest",)),
        Board("uneven-pairs", "Five CNOTs that favour some pairs", "Where the qubits live decides how many Bell pairs are needed", ("weighted-homes-initial",)),
        Board("direct-or-relay", "One control, two targets", "T before and T<sup>†</sup> after, on the first target", ("source-direct",)),
        Board("channels", "Three CNOTs on five qubits", "Two CNOTs in a row, and one that shares nothing with them", ("independent-channels",)),
        Board("relay-beside", "Relayed CNOT beside a direct one", "A CNOT through a third qubit, and one that shares nothing with it", ("relay-batch-order",)),
        Board("one-copy", "One control, three targets and a ZZ rotation", "Every CNOT reads the same control", ("shared-control",)),
        Board("relay-phase", "Relayed CNOT beside a direct one, with a phase", "The control of the relayed CNOT carries a T", ("relay-and-independent-cnot",)),
        Board("relay-cnot", "CNOT relayed by a third qubit", "Four CNOTs through the qubit between, which ends as it began", ("relay-from-two-controllers",)),
        Board("relay-bridge", "CNOT past a qubit with a phase", "The qubit between them keeps its phase", ("bridge",)),
        Board("early-pair", "One control, two targets, with T between", "T<sup>†</sup> before and T after the first CNOT, on its target", ("overlap-triangle",)),
        Board("order-three", "Three CNOTs, one independent of the others", "The independent one can run beside either of the others", ("paired-cnot-order",)),
        Board("order-four", "Two chains of two CNOTs", "In each chain control and target change places", ("two-cnot-chains",)),
        Board("order-six", "Six CNOTs on five qubits", "At most two of them can run side by side", ("critical-bell-chain",)),
    )),
    Field("rounds", "Repeated rounds", "The same gates again and again: what a machine keeps up.", (
        Board("fanout-2", "Fan-out, 2 rounds", "H on one qubit, then a CNOT to each of two others", ("fanout-return",)),
        Board("fanout-32", "Fan-out, 32 rounds", "H on one qubit, then a CNOT to each of two others", ("fanout-32-one-port",)),
        Board("cnot-5", "Five CNOTs in alternating directions", "Between T gates on two qubits", ("alternating-remote-phase",)),
        Board("ghz-rounds-2", "GHZ circuit, 2 rounds", "H, then a CNOT along each step of a line", ("repeat-joint-shuttles",)),
        Board("bell-rounds-3", "Two Bell circuits at once, 3 rounds", "H and a CNOT on each of two pairs of qubits", ("independent-source",)),
        Board("bell-rounds-12", "Two Bell circuits at once, 12 rounds", "H and a CNOT on each of two pairs of qubits", ("parallel-rounds",)),
        Board("bell-rounds-128", "Two Bell circuits at once, 128 rounds", "H and a CNOT on each of two pairs of qubits", ("independent-128",)),
    )),
)


class Metric(NamedTuple):
    id: str
    title: str
    about: str


#: what a board can be ranked by; the lower the better, all of them
METRICS = (
    Metric("units", "QCCDs", "the units of the machine"),
    Metric("lanes", "Factory lanes", "how many Bell pairs all the factories together can prepare at a time"),
    Metric("zones", "Trap zones", "the places where an ion can rest, in the units and in their factories"),
    Metric("pairs", "Bell pairs", "the pairs the program uses"),
    Metric("ms", "Time, ms", "the machine's clock from the first instruction to the last, in the recorded run"),
)
TRIES = "how often the factories tried until those pairs were good, in the recorded run"
AT_ONCE = "the most Bell pairs that exist at the same moment, in the recorded run"
SHORT = 6                                         # a longer board opens on its first rows

HINTS = {
    "distributed:rank": {"t": "Rank by", "d": "Choose the number this circuit's designs are ranked by. Lower is better for all of them."},
    "distributed:more": {"t": "Show all designs", "d": "Show every design of this circuit, or only the first of the ranking."},
}

CSS = """
.hs .hs-fields a{border:1px solid #cfdcee;border-radius:12px;padding:2px 10px;background:#f5f9ff;text-decoration:none}
.hs .hs-by a{color:inherit;white-space:nowrap}
.hs table.hs-short tbody tr:nth-child(n+%d){display:none}
.hs .hs-more{font:13px/1.3 system-ui,-apple-system,"Segoe UI",sans-serif;margin-top:8px;padding:4px 12px;border:1px solid #cfdcee;border-radius:12px;background:#f5f9ff;color:#1d5fae;cursor:pointer}
""" % (SHORT + 1)

JS = r"""
(function(){
  document.querySelectorAll('.hs .hs-more').forEach(function(b){
    var table = b.parentNode.querySelector('table'), all = b.textContent;
    function set(open){
      table.classList.toggle('hs-short', !open);
      b.textContent = open ? 'Show the first ones only' : all;
      b.setAttribute('aria-expanded', open);
    }
    b.addEventListener('click', function(){ set(table.classList.contains('hs-short')); });
    b.hidden = false; set(false);
  });
  /* an experiment's address from before the guide was a page of its own */
  function moved(){
    var id = decodeURIComponent(location.hash.slice(1));
    if (id && !document.getElementById(id)) location.replace('guide.html#' + id);
  }
  addEventListener('hashchange', moved); moved();
})();
"""


# --------------------------------------------------------------------------- what a design's page says

class Design(NamedTuple):
    slug: str
    title: str
    circuit: tuple
    qubits: int
    gates: int
    joint: int                                    # gates on two qubits
    units: list                                   # each unit's floorplan
    values: dict                                  # the metrics
    at_once: int                                  # the most pairs that exist at one moment
    tries: int
    checks: int
    ham: str | None


def record(page: str) -> dict:
    """The data of a design page, as its own scripts read it."""
    return json.loads(page.split('<script id="data" type="application/json">', 1)[1].split("</script>", 1)[0])


def shape(source: str) -> tuple:
    """The circuit without the names of its qubits and without the order of gates that share none: two texts of
    the same circuit give the same shape.  Gates stand in layers; in a layer, by what comes before and after them."""
    from ..distributed.ir.check import read_qasm
    gates = read_qasm(source)[1]

    def cones(order) -> list:
        """For each gate a hash of everything that reaches it along the wires, in this direction."""
        last, out = {}, {}
        for i in order:
            g = gates[i]
            out[i] = sha256(repr((g.name, g.params, [last.get(q) for q in g.args])).encode()).hexdigest()
            last.update({q: (out[i], k) for k, q in enumerate(g.args)})
        return [out[i] for i in range(len(gates))]

    keys = list(zip(cones(range(len(gates))), cones(reversed(range(len(gates))))))
    depth, layers, seen, out = {}, {}, {}, []
    for i, g in enumerate(gates):
        d = 1 + max(depth.get(q, 0) for q in g.args)
        depth.update(dict.fromkeys(g.args, d))
        layers.setdefault(d, []).append(i)
    for d in sorted(layers):
        for i in sorted(layers[d], key=lambda i: (keys[i], [seen.get(q, len(gates) * 3) for q in gates[i].args])):
            g = gates[i]
            out.append((g.name, g.params, tuple(seen.setdefault(q, len(seen)) for q in g.args)))
    return tuple(out)


def read(slug: str, page: str) -> Design:
    r = record(page)
    layers = {x["id"]: x for x in r["layers"]["layers"]}
    text = {i: "\n".join("".join(part for _, part in line) for line in layers[i]["lines"]) for i in ("ham", "src") if i in layers}
    checks = [c["ok"] for x in layers.values() for c in x["checks"]]
    rules = [x["verdict"] for x in r["ruleset"]["results"]]
    if not all(checks) or "fails" in rules:
        raise ValueError(f"{slug} fails a check, so it cannot be listed")
    marks, machine = r["notes"]["marks"], r["notes"]["machine"]
    said = [m["label"] for m in marks]
    gates = shape(text["src"])
    values = dict(units=len(machine["modules"]), lanes=sum(len(set(m["factoryLanes"])) for m in machine["modules"] if m["ports"]),
                  zones=r["arch"]["summary"]["n_sites"], pairs=len(machine["pairs"]),
                  ms=max(float(t) for m in marks for t in re.findall(r"-([\d.]+) ms", m["note"])))
    return Design(slug, r["headline"], gates, len({q for g in gates for q in g[2]}), len(gates), sum(len(g[2]) > 1 for g in gates),
                  [m["architecture"] for m in machine["modules"]], values,
                  max(sum(kind in ("pair", "copy") for *_, kind, _ in ties) for ties in r["layers"]["now"]["ties"]),
                  (said.count("accept") + said.count("reject")) // 2, len(checks) + rules.count("holds"), text.get("ham"))


def assign(designs: dict, complete: bool = True) -> dict:
    """Every board's designs with what their circuits do, best time first.

    A build that left studies out (`studies.Studies`) is not `complete`: a board lists the designs there
    are, and a board without any is dropped."""
    owner = {}
    for board in (b for f in FIELDS for b in f.boards):
        for named in board.designs:
            slug, does = (named, "") if isinstance(named, str) else named
            if slug not in designs:
                if not complete:
                    continue
                raise ValueError(f"the board {board.id} names a design that is not built: {slug}")
            if owner.setdefault(designs[slug].circuit, (board.id, does)) != (board.id, does):
                raise ValueError(f"the circuit of {slug} is on two boards: {board.id} and {owner[designs[slug].circuit][0]}")
    out = {b.id: [] for f in FIELDS for b in f.boards}
    for d in designs.values():
        if d.circuit not in owner:
            if not complete:
                continue
            raise ValueError(f"no board takes the circuit of {d.slug}: add one to FIELDS in {Path(__file__).name}")
        board, does = owner[d.circuit]
        out[board].append((d, does))
    if not complete:
        out = {k: v for k, v in out.items() if v}
    for k, v in out.items():
        if complete and len({frozenset(d.units) for d, _ in v}) < 2:
            raise ValueError(f"the board {k} has one architecture: compile its circuit onto another (distributed_programs.CASES)")
    return {k: sorted(v, key=lambda x: (x[0].values["ms"], x[0].slug)) for k, v in out.items()}


# --------------------------------------------------------------------------- the page

def esc(x) -> str:
    return html.escape(str(x), quote=True)


def shown(key: str, d: Design) -> str:
    return f"{d.values[key]:,.2f}" if key == "ms" else f"{d.values[key]:,}"


def machine_words(units: list) -> str:
    counts: dict = {}
    for u in units:
        counts[u] = counts.get(u, 0) + 1
    return ", ".join(esc(FLOORPLANS.get(u, u)) + (f" ×{n}" if n > 1 else "") for u, n in counts.items())


def columns(cell, unranked: str, tag: str) -> str:
    """One row's numbers, or their heads.  The last column shows the number the board is ranked by, and that
    number's own column is hidden meanwhile (`RANK_JS`); a board opens ranked by time."""
    time, hidden, last = METRICS[-1], ' style="display:none"', "hs-rank" if tag == "th" else "hs-rankv"
    out = "".join(f'<{tag} data-k="{m.id}"{hidden if m is time else ""}{cell(m)}</{tag}>' for m in METRICS)
    return out + unranked + f'<{tag} class="{last}"{cell(time)}</{tag}>'


def under(d: Design, does: str, guide: dict) -> str:
    parts = [does, machine_words(d.units)]
    if d.slug in guide:
        parts.append(f'<a href="guide.html#{guide[d.slug]}" title="the experiment this design was made for">in the guide</a>')
    return '<div class="hs-by">' + " · ".join(p for p in parts if p) + "</div>"


def board_card(b: Board, rows: list, guide: dict) -> str:
    first = rows[0][0]
    says, chips = b.says, [f"<b>{first.qubits}</b> qubits"]
    if len({d.gates for d, _ in rows}) == 1:
        chips.append(f"<b>{first.gates}</b> gates, <b>{first.joint}</b> of them on two qubits")
    if first.ham:
        from ..hamsim.lang import ham as hamlang
        from ..hamsim.site import _statement
        prog = hamlang.parse(first.ham)
        says, ev = hamlang.to_html(_statement(prog, "H")), prog.evolve
        chips += [", ".join(f"{hamlang_name(k)} = {v:g}" for k, v in prog.params.items()),
                  f"t = {ev['t']:g}, δt = {ev['dt']:g}, order {ev['order']}"]
    chips.append(f"<b>{len(rows)}</b> design{'' if len(rows) == 1 else 's'}")
    opts = "".join(f'<option value="{m.id}" data-better="low" data-title="{esc(m.title)}" title="{esc(m.about)}"'
                   f'{" selected" if m.id == "ms" else ""}>{m.title} ↓ lower is better</option>' for m in METRICS[::-1])
    body = []
    for i, (d, does) in enumerate(rows, 1):
        data = " ".join(f'data-{k}="{v!r}"' for k, v in d.values.items())
        said = esc(json.dumps({m.id: shown(m.id, d) for m in METRICS}))
        body.append(f'<tr {data} data-shown="{said}"><td>{i}</td><td class="hs-name"><a href="designs/{d.slug}/">{esc(d.title)}</a>'
                    f'{under(d, does, guide)}</td>'
                    + columns(lambda m: ">" + shown(m.id, d), f"<td>{d.at_once}</td><td>{d.tries:,}</td>", "td") + "</tr>")
    more = (f'<button type="button" class="hs-more" data-hint="distributed:more" hidden>Show all {len(rows)} designs</button>'
            if len(rows) > SHORT + 1 else "")
    return (f'<div class="hs-inst" id="{b.id}"><div class="hs-top"><div><h3>{b.title}</h3>'
            f'<div class="hs-formula">{says}</div><div class="hs-chips">' + "".join(f"<span>{c}</span>" for c in chips)
            + f'</div></div><div class="hs-rankby">Rank by <select data-hint="distributed:rank" aria-label="rank by">{opts}</select></div></div>'
            '<div class="tw"><table class="hs-lb"><thead><tr><th>#</th><th class="hs-name">Design</th>'
            + columns(lambda m: f' title="{esc(m.about)}">{m.title}', f'<th title="{esc(AT_ONCE)}">Pairs at once</th>'
                      f'<th title="{esc(TRIES)}">Factory attempts</th>', "th")
            + f'</tr></thead><tbody>{"".join(body)}</tbody></table>{more}</div></div>')


def hamlang_name(k: str) -> str:
    return {"\\Delta": "Δ"}.get(k, k.lstrip("\\"))


def index_body(designs: dict, guide: dict, complete: bool = True) -> str:
    """`designs`: every design by its slug (`read`).  `guide`: the guide's section for a design, where it has one."""
    taken = assign(designs, complete)
    circuits = len(taken)
    plans = {u for d in designs.values() for u in d.units}
    b = ['<div class="hs">', f"<h1>{TITLE}</h1>", f'<p class="hs-goal"><b>Goal</b>{GOAL}</p>',
         '<div class="hs-chips" title="a design is listed only when every check of every layer passes">'
         f"<span><b>{circuits}</b> circuits</span><span><b>{len(designs)}</b> designs</span>"
         f"<span><b>{len(plans)}</b> QCCD floorplans</span>"
         f"<span><b>{sum(d.checks for d in designs.values()):,}</b> checks, all pass</span></div>",
         '<p class="sub">A design is a circuit compiled onto a machine. Its page plays every QCCD and factory together, with each '
         "program beside the ions: the circuit, the unit that does each gate, the program of every unit and factory, and the ion moves. "
         "The runtime in the header of that page is the time ranked here. "
         'Press Edit there to change a program and check it again. <a href="guide.html">The guide</a> explains the programs, the '
         "experiments and the proofs.</p>",
         '<nav class="hs-chips hs-fields" aria-label="kinds of algorithm">'
         + "".join(f'<a href="#{f.id}">{f.title}</a>' for f in FIELDS) + "</nav>"]
    for f in FIELDS:
        b.append(f'<h2 id="{f.id}">{f.title}</h2><p class="sub">{f.about}</p>')
        b += [board_card(x, taken[x.id], guide) for x in f.boards if x.id in taken]
    b.append('<p class="hs-legend"><b>Numbers.</b> All are concrete: read off the program that the design\'s page plays. The time is that of '
             "one recorded run. A Bell pair can fail and is then made again, so a run with more factory attempts takes longer on the same "
             "machine: compare times between rows with equal attempts. The guide gives the worst case for the experiments where it is "
             "proved.</p></div>")
    return "\n".join(b)


def index_html(folder: Path, body: str, complete: bool = True) -> dict:
    """The page's body, style and hints: `body` is the guide's, whose links say which designs there are."""
    from ..hamsim.site import CSS as SHARED, RANK_JS
    guide: dict = {}
    for section in re.split(r"(?=<h2[ >])", body)[1:]:
        if m := re.match(r'<h2 id="([^"]*)">', section):
            for slug in re.findall(r'href="designs/([^"#/]+)/"', section):
                if m[1] not in ("programs", "distributed-machines"):
                    guide.setdefault(slug, m[1])
    slugs = dict.fromkeys(re.findall(r'href="designs/([^"#/]+)/"', body))
    if not complete:
        slugs = [s for s in slugs if (folder / "designs" / s / "index.html").is_file()]
    with ThreadPoolExecutor(8) as pool:                 # a page just written is slow to open: a virus scanner reads it first
        designs = dict(zip(slugs, pool.map(
            lambda s: read(s, (folder / "designs" / s / "index.html").read_text(encoding="utf-8")), slugs)))
    script = ("<script>window.QCCD_HINTS = Object.assign(window.QCCD_HINTS || {}, " + json.dumps(HINTS) + ");</script>"
              "<script>" + RANK_JS + JS + "</script>")
    return dict(body=index_body(designs, guide, complete) + script, css=SHARED + CSS)


def index_entries() -> list[dict]:
    """The site search's entries: the section, its fields and its circuits."""
    plain = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s))
    return ([{"t": TITLE, "d": "circuits split over several QCCDs, a leaderboard for each", "u": "distributed/", "k": "page"}]
            + [{"t": plain(b.title), "d": f"{TITLE} · {f.title}", "u": f"distributed/#{b.id}", "k": "task"} for f in FIELDS for b in f.boards])
