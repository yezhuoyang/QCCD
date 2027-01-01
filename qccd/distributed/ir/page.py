"""The layers of a distributed design page: circuit, distributed circuit, unit programs.

`payload` gives `render_html(layers=...)` the three texts beside the gates and the hardware
listing, what each hardware instruction does in each of them (`steps`), and a line that says what
is true at that moment (`now`): which pairs are being tried for, which copies are open, what was
read.  Everything on it is read off the case; the checks are run again when a page is built.

`texts` is the part that needs only the texts: the page's own checker (`web.py`) calls it in the
reader's browser, so nothing here imports more than the standard library before `payload`.
"""
from __future__ import annotations

import re

from typing import TYPE_CHECKING

from . import hamiltonian
from .check import Programs, check_dqc, check_machine, check_net, plain, read_qasm
from .program import Close, Gate, Relay, Share, lower

if TYPE_CHECKING:
    from .case import Case

__all__ = ["payload", "texts", "text_checks", "layer", "receipt", "row", "HINTS"]

_ROT = {"rz", "rx", "ry", "rzz", "p", "u", "u1", "u2", "u3", "crz", "crx", "cry", "cp", "cu1", "cu3", "t", "tdg"}
_WORDS = {"share": "ec", "close": "ec", "relay": "ec", "try": "prep", "deliver": "move", "receive": "move",
          "send": "move", "await": "move", "measure": "meas", "reset": "prep"}
_KW = {"machine", "unit", "link", "holds", "from", "to", "through", "channel", "until", "heralded", "if",
       "OPENQASM", "include", "qreg", "creg"}
_GATES = {"h", "x", "y", "z", "s", "sdg", "t", "tdg", "sx", "sxdg", "id", "rx", "ry", "rz", "p", "u", "u1", "u2", "u3",
          "cx", "cy", "cz", "ch", "swap", "ccx", "crx", "cry", "crz", "cp", "cu1", "cu3", "rzz"}
_TOKEN = re.compile(r'(//.*)|("[^"]*")|(\d+(?:\.\d+)*)|([A-Za-z][A-Za-z0-9_]*)|(\s+)|(.)')


def paint(line: str) -> list[list[str]]:
    """The line as [class, text] parts (the classes of `js/layers.css`)."""
    out, first = [], True

    def add(cls, text):
        if out and out[-1][0] == cls and cls in ("", "com"):
            out[-1][1] += text
        else:
            out.append([cls, text])

    for com, s, num, word, sp, other in _TOKEN.findall(line):
        if com:
            add("com", com)
        elif s:
            add("str", s)
        elif num:
            add("num", num)
        elif word in _WORDS:
            add("tg-" + _WORDS[word], word)
        elif word in _GATES and first:
            add("tg-rot" if word in _ROT else "tg-gate", word)
        elif word in _KW:
            add("kw", word)
        elif re.fullmatch(r"M\d+", word):
            add("kind", word)
        else:
            add("", word or sp or other)
        if word:
            first = word in ("if", "relay") or bool(re.fullmatch(r"M\d+|e\d+|sign|a|b", word)) or (first and word in _KW)
    return out


def _note(t, d, f="", k=""):
    return dict(t=t, d=d, f=f, k=k)


_GATE_NOTE = {"h": "Hadamard", "cx": "CNOT: the target flips when the control is 1", "rzz": "exp(-i θ/2 Z⊗Z), one "
              "two-spin term of a Hamiltonian. It changes neither qubit's value, so a copy of either one will do",
              "rz": "a turn about Z", "rx": "a turn about X", "cz": "a sign when both qubits are 1"}
NOTES = {
    "dqc": {
        "machine": _note("The machine", "Its units, links and factories are fixed: the compiler does not choose them."),
        "unit": _note("A computing unit", "One QCCD with its floorplan and the qubits that live in it. A qubit never "
                      "leaves its unit; other units get copies of it.", "unit M0 race8 holds q[0];"),
        "link": _note("A link between two units", "Two Bell factories, one in each unit, joined by an optical channel. "
                      "Links on the same channel take turns.", "link M0 -- M1 channel 0;"),
        "share": _note("Share a qubit with another unit", "Uses one Bell pair to let the other unit read this qubit: "
                       "from here on q[0] is written q[0]@e0 there. While a copy is open, only gates that read the "
                       "qubit may touch it.", "share e0: q[0] from M0 to M1;", "ec"),
        "close": _note("Erase a copy", "The copy is measured so that nothing is learned about the qubit, the result is "
                       "sent home, and the pair is spent.", "close e0;", "ec"),
        "relay": _note("A CNOT through a unit in between", "The next four gates are one CNOT between units that have no "
                       "link. The qubit in between gets its state back.", "relay cx q[0], q[2] through q[1];", "ec")},
    "net": {
        "link": _note("The factory of a link", "Makes the pairs its two units share, one after another, in this order. Where "
                      "pairs of several links need the same loading port, they queue for it."),
        "unit": _note("One unit's own program", "It runs on the unit's own clock. It touches only the unit's ions and "
                      "waits only where it says `receive` or `await`."),
        "try": _note("Try until the detectors herald a pair", "One attempt makes two weak pairs of light and ion and "
                     "distils them to one. It succeeds with probability 0.32; a failed attempt touches no data, so the "
                     "factory simply tries again.", "try e0 until heralded;", "prep"),
        "deliver": _note("Bring the pair to the units", "Each half is carried to a loading port of its unit.",
                         "deliver e0 to M0.S2, M1.C3;", "move"),
        "receive": _note("Wait for this unit's half of a pair", "The ion is at the loading port when this is done.",
                         "receive e0;", "move"),
        "measure": _note("Read an ion", "The result is a bit of the pair: e0.a at the unit that shares, e0.b at the unit "
                         "that receives. Both are fair coins and say nothing about the data.", "e0.a = measure e0;", "meas"),
        "reset": _note("Empty the ion", "It goes back to the port, and the factory may bring the next pair there.",
                       "reset e0;", "prep"),
        "send": _note("Send a bit", "An ordinary message, one microsecond on the way.", "send e0.a to M1;", "move"),
        "await": _note("Wait for a bit", "The unit goes on when the message is there.", "await e0.a from M0;", "move"),
        "if": _note("A correction that depends on a bit", "The compiled pulses are there for either value; when the bit is "
                    "0 their slot passes and nothing is applied.", "if (e0.a) x e0;"),
        "sign": _note("What the herald said", "The detectors tell which of two Bell states was made; a z makes it the "
                      "one the program expects.")},
}
for _lang in ("dqc", "net", "src"):
    for _g in sorted(_GATES):              # a set: sorted, so the same page is the same bytes every build
        NOTES.setdefault(_lang, {}).setdefault(_g, _note(_g, _GATE_NOTE.get(_g, "a gate of the circuit"), "",
                                                         "rot" if _g in _ROT else "gate"))

HINTS = {
    "layers-view": dict(t="Layers view", d="Every program between the circuit and the ions, a column each: the circuit, the "
                        "distributed circuit, the program of every unit and factory, the gates, the hardware instructions. "
                        "Play moves through all of them together."),
    "layers-line": dict(t="A line of one program", d="Click to light what it comes from and what it becomes in the other "
                        "programs, and to take the animation to the first instruction that performs it. Click again to "
                        "clear. The amber line is being executed; a pale line in a unit's program is where that unit "
                        "stands. Every highlighted word has a card."),
    "layers-now": dict(t="What is true now", d="The machine's clock when this instruction starts, how many gates of the circuit "
                       "are done, how many Bell pairs exist, the pairs the factories are trying for and at which attempt, "
                       "the copies that are open, and the last bits read. The units and factories work at the same time; the Studio's runtime "
                       "is the moment the last of them is done."),
    "layers-edit": dict(t="Edit the programs", d="Turn every program above the hardware into a text box. Check runs the checks "
                        "again on what you wrote, here in the page: a gate in the wrong unit, a copy that is never closed, a "
                        "unit that waits for ever, each named with its line. Done goes back to the checked view."),
    "layers-text": dict(t="A program, to edit", d="Ctrl+Enter checks all of them."),
    "layers-run": dict(t="Check", d="Check the programs as they stand, each against the one above it. A failed check names its line."),
    "layers-lower": dict(t="Compile", d="Write every program below the first one you changed again, then check. Change which unit "
                         "holds which qubit, in the first lines of the distributed circuit, and the circuit is distributed "
                         "again for that placement."),
    "layers-reset": dict(t="Reset", d="Put back the published programs. The animation runs these."),
    "layers-step": dict(t="One statement back or forward", d="Take the animation to the next or the previous statement of "
                        "this program that starts to be performed."),
}


def receipt(c: Case) -> dict:
    """The evidence that costs time: Lean's verdict on what the hardware program did, and its
    simulation on a random state.  Kept with the compiled case and checked by hash."""
    from . import proof
    from .readback import run, simulate

    done = run(c.hw, c.p, c.net)
    out = dict(proof.judge([proof.case_text(c, done)])[0], steps=len(done))
    if len(c.p.homes) <= 12:
        out["simulation"] = simulate(c.hw, c.p, c.net, c.source, c.attempts)
    return out


def row(ok, claim: str, how: str, line=None) -> dict:
    return dict(ok=bool(ok), claim=claim, how=how, line=line)


def text_checks(c: Programs, machine: dict) -> dict[str, list[dict]]:
    """Every check that needs only the texts and the machine's description."""
    remote = sum(len({c.p.homes[q] for q in g.args}) > 1 for g in c.source)
    shares, first = len(c.p.shares), next((s.line for s in c.p.body if isinstance(s, Share)), None)
    src = [row(True, f"{len(c.p.homes)} qubits, {len(c.source)} gates",
               f"{remote} of them between qubits of different units", c.source[0].line if c.source else None)]
    dqc = check_machine(c.p, machine) + check_dqc(c.p, c.source)
    if all(r["ok"] for r in dqc):
        dqc.append(row(True, f"{shares} Bell pair{'s' * (shares != 1)} for {remote} gate{'s' * (remote != 1)} between units",
                       "one pair serves every gate up to the next change of its qubit" if shares < remote else
                       "one pair for each step between two units", first))
    return dict(src=src, dqc=dqc, net=check_net(c.net, c.p))


def _checks(c: Case, done, said: dict) -> dict[str, list[dict]]:
    import hashlib

    from . import proof

    text = proof.case_text(c, done)
    if said["case"] != hashlib.sha256(text.encode()).hexdigest() or said["checker"] != proof.fingerprint():
        raise ValueError("the Lean verdict is for another case or another checker: judge it again")
    out = text_checks(c, c.machine)
    net = out["net"]
    net.append(row(said["accept"], "Every run of these programs finishes, and gives the circuit's result", said["why"] or
                   "proved by Lean, theorem accept_sound: the units and factories are one concurrent machine, specified as in "
                   "Lamport's TLA. However fast each unit is, whatever is heralded and read and however often a factory "
                   "fails, the units never wait for each other for ever, and no loading port gets two ions"))
    net.append(row(said["accept"], "The hardware program is one of these runs", said["why"] or
                   f"{said['steps']} steps, read back from its pulses and followed to the end by the Lean checker. Its clock "
                   "keeps what happened first before what depends on it"))
    if not c.compiled:
        net.append(row(True, "Compiled for the outcomes of this run",
                       "corrections whose bit was 0 were left out of the compiled program"))
    if sim := said.get("simulation"):
        net.append(row(abs(sim["fidelity"] - 1) < 1e-9 and sim["oddsOff"] < 1e-9,
                       "Simulated on a random state, the hardware program gives the circuit's result",
                       f"fidelity {sim['fidelity']:.9f} with the outcomes of this run; {sim['readouts']} readouts, each "
                       "a fair coin"))
    out["ham"] = hamiltonian.check(c.ham, c.source, len(c.p.homes)) if c.ham else []
    return out


def _source_links(c: Programs) -> tuple[dict[int, list[int]], dict[int, list[int]]]:
    """Line of the circuit <-> lines of the distributed circuit."""
    from .check import _wanted

    left = [(w, g.line) for w, g in _wanted(c.p, c.source)[0]]
    down, up, uses = {}, {}, {}

    def link(a, b):
        if a and b and b not in down.setdefault(a, []):
            down[a].append(b)
            up.setdefault(b, []).append(a)

    for s in c.p.body:
        if isinstance(s, Gate):
            key = (s.name, s.params, tuple(a.qubit for a in s.args))
            i = next((i for i, (w, _) in enumerate(left) if w == key), None)
            if i is None:                          # an edited gate the source does not have
                continue
            line = left.pop(i)[1]
            link(line, s.line)
            for a in s.args:
                if a.pair is not None:
                    uses.setdefault(a.pair, []).append(line)
    parent = {s.pair: s.of.pair for s in c.p.shares.values()}
    for e in sorted(parent, reverse=True):          # a copy in the middle serves what it was copied for
        if parent[e] is not None:
            uses.setdefault(parent[e], []).extend(uses.get(e, []))
    for s in c.p.body:
        if isinstance(s, (Share, Close)):
            for line in uses.get(s.pair, []):
                link(line, s.line)
    for s in c.p.body:
        if isinstance(s, Relay):
            line = next((g.line for g in c.source if g.name == "cx" and g.args == (s.a, s.c)), None)
            link(line, s.line)
    return down, up


TITLES = dict(ham=("Hamiltonian", "model.ham"), src=("Circuit", "circuit.qasm"),
              dqc=("Distributed circuit", "machine.dqc"), net=("Unit programs", "units.net"))


def layer(k: str, text: str, checks: list[dict]) -> dict:
    """One column: its lines painted, a card for every word, its checks."""
    from ...hamsim.lang.stack import notes as ham_notes
    from ...hamsim.lang.stack import paint as ham_paint

    title, file = TITLES[k]
    write = (lambda x: ham_paint("ham", x)) if k == "ham" else paint
    return dict(id=k, title=title, file=file, lines=[write(x) for x in text.rstrip("\n").split("\n")],
                notes=ham_notes("ham") if k == "ham" else NOTES[k], checks=checks)


def texts(c: Programs, checks: dict[str, list[dict]]) -> tuple[dict, dict]:
    """The payload of the texts alone, and what `payload` needs to join them to the hardware: the
    line of every step in the unit programs and above."""
    down, up = _source_links(c)
    stmt = [c.p.body[i].line for _, i in lower(c.p)]
    dqc_net: dict[int, list[int]] = {}
    row_of = {}                                   # (block, position) -> (line, line of the distributed circuit)
    blocks = [*((("link", *k), v) for k, v in c.net.links.items()), *((("unit", u), v) for u, v in c.net.units.items())]
    for key, ops in blocks:
        for k, o in enumerate(ops):
            if o.event is not None:                # an edited program may have steps the circuit has not
                row_of[key, k] = (o.line, stmt[o.event])
                dqc_net.setdefault(stmt[o.event], []).append(o.line)
    pair_row = {}                                 # pair -> (line of try, line of deliver, line of share)
    for key, ops in blocks:
        if key[0] == "link":
            for k, o in enumerate(ops):
                if (key, k) in row_of:
                    pair_row.setdefault(o.pair, []).append(row_of[key, k])

    ham_src = {}
    if c.ham and hamiltonian.circuit(c.ham).split() == c.text.split():     # else which gate does which term is not known
        ham_src = {k: list(v) for k, v in hamiltonian.links(c.ham).items()}
    terms: dict[int, list[int]] = {}              # line of the circuit -> lines of the Hamiltonian
    for h, lines in ham_src.items():
        for x in lines:
            terms.setdefault(x, []).append(h)

    layers = [layer(k, x, checks[k]) for k, x in (("ham", c.ham), ("src", c.text), ("dqc", c.dqc), ("net", c.units)) if x]
    code = [x.split("//")[0].strip() for x in c.units.split("\n")]
    layers[-1]["panes"] = [[i + 1, code.index("}", i) + 1] for i, x in enumerate(code) if x.endswith("{")]
    joins = {**({"ham:src": ham_src} if c.ham else {}), "src:dqc": down, "dqc:net": dqc_net}
    return (dict(v=1, layers=layers, links=joins, hints=HINTS, cols=["dqc", "net", "hw"], note="", machine=c.p.machine,
                 view="every program between the circuit and the ions, a column each"),
            dict(row_of=row_of, pair_row=pair_row, up=up, terms=terms))


def payload(c: Case, said: dict) -> dict:
    from .readback import run

    done = run(c.hw, c.p, c.net)
    out, at = texts(c, _checks(c, done, said))
    row_of, pair_row, up, terms = at["row_of"], at["pair_row"], at["up"], at["terms"]
    steps = {}
    for ins in c.hw.prog.instructions:
        meta = ins.meta
        if meta.get("factory") and "job" in meta:
            tries, deliver = pair_row[c.hw.pair_of[meta["job"]]]
            line, d = deliver if meta.get("decision") == "accept" else tries
        elif ins.id in c.hw.step:
            u, k = c.hw.step[ins.id]
            line, d = row_of[("unit", u), k]
        else:
            continue
        steps[str(ins.id)] = [*([sorted({h for x in up.get(d, []) for h in terms.get(x, [])})] if c.ham else []),
                              up.get(d, []), [d], [line]]
    # what the page's checker is given with the edited texts (`web.check`)
    out.update(steps=steps, now=_now(c))
    _, read = read_qasm(c.text)
    if [g[:3] for g in (read if c.compiled else plain(read))] == [g[:3] for g in c.source]:
        out["edit"] = dict(layers=[x["id"] for x in out["layers"]],
                           base=dict(machine=dict(c.machine, name=c.p.machine), plain=not c.compiled,
                                     ran=[_tell(d.event) for d in done if d.event and d.ok]))
    return out                       # else the run was routed gate by gate: its text is not what it did


def _tell(e) -> list:
    """An event as JSON; `web` reads it back."""
    return [e.op, e.unit, e.pair, e.qubit, e.other, e.label, [[a.qubit, a.pair] for a in e.args]]


SAID = 6                                          # so many pairs are named one by one; more are counted


def _now(c: Case) -> dict:
    """What is true after each instruction: `said`, a line of text parts, and `ties`, the pairs of
    ions to join on the machine.  Only the changes are kept; `at` gives each instruction's.

    A tie is [ion, ion, kind, label]: `try` while the factories work on a pair, `lost` after a
    failed attempt, `pair` once it is heralded, `copy` while a qubit is shared."""
    shares, made, steps = c.p.shares, c.net.units, lower(c.p)
    names = c.hw.names(c.p)
    gates = sum(ev.op == "gate" for ev, _ in steps)
    ties, tries, bits, done, left, landed = {}, {}, [], 0, {}, {}
    for key in c.hw.step.values():
        left[key] = left.get(key, 0) + 1
    corrected = {steps[made[u][k].event][0].pair for u, k in left if steps[made[u][k].event][0].op == "fixX"}
    said, joined, at, last, clock = [], [], {}, None, {}

    flying = {}                                   # pair -> {unit: the ion its factory works on}

    def halves(e):
        s, now = shares[e], flying.get(e, {})
        return [now.get(u, names["e", e, u]) for u in (s.src, s.dst)]

    for ins in c.hw.prog.instructions:
        meta = ins.meta
        if meta.get("factory") and "job" in meta:
            e = c.hw.pair_of[meta["job"]]
            flying.setdefault(e, {})[c.units_named[meta["qccd"]]] = ins.participants[0].ion
            if meta.get("decision") == "accept":
                landed[e] = landed.get(e, 0) + 1
                if landed[e] == 2:
                    ties[e] = [*halves(e), "pair", f"e{e}"]
            else:
                kind = "lost" if meta.get("decision") else "try"
                tries[e] = meta["attempt"] + 1
                ties[e] = [*halves(e), kind, f"e{e}: attempt {tries[e]}" + (" failed" if kind == "lost" else "")]
        elif ins.id in c.hw.step:
            key = u, k = c.hw.step[ins.id]
            left[key] -= 1
            o = made[u][k]
            ev = steps[o.event][0]
            if left[key] == 0:
                done += ev.op == "gate"
                # a copy is there once its correction is done, or known not to be needed
                if ev.op == "fixX" or (ev.op == "readA" and o.kind == "measure" and ev.pair not in corrected):
                    s = shares[ev.pair]
                    of = names["q", s.qubit] if s.of.pair is None else names["e", s.of.pair, s.src]
                    ties[ev.pair] = [of, names["e", ev.pair, s.dst], "copy", f"q[{s.qubit}] shared (e{ev.pair})"]
                if o.kind == "measure":
                    bits.append((*o.bit, c.hw.bits[o.bit]))
                    if o.bit[1] == "b":
                        ties.pop(ev.pair, None)
        by = lambda *kinds: [(e, t) for e, t in sorted(ties.items()) if t[2] in kinds]  # noqa: E731
        parts = [["Gates done", f"{done} of {gates}"], ["Bell pairs alive", str(len(by("pair", "copy")))]]
        say = lambda rows, thing: ", ".join(rows) if len(rows) <= SAID else f"{len(rows)} {thing}"  # noqa: E731
        if at_work := by("try", "lost"):
            parts.append(["Factories", say([f"M{shares[e].src}–M{shares[e].dst}, {t[3]}" for e, t in at_work],
                                           f"at work, up to attempt {max(tries[e] for e, _ in at_work)}")])
        if by("pair"):
            parts.append(["Ready", say([f"e{e}" for e, _ in by("pair")], "pairs")])
        if by("copy"):
            parts.append(["Shared", say([f"q[{shares[e].qubit}] in M{shares[e].dst} (e{e})" for e, _ in by("copy")], "copies")])
        if bits:
            parts.append(["Last read", ", ".join(f"e{e}.{b} = {v}" for e, b, v in bits[-2:])])
        state = parts, [ties[e] for e in sorted(ties)]
        if state != last:
            said.append(parts)
            joined.append(state[1])
            last = state
        at[str(ins.id)] = len(said) - 1
        if ins.t0 is not None:
            clock[str(ins.id)] = round(ins.t0 / 1e6, 3)
    end = max((ins.t1 for ins in c.hw.prog.instructions if ins.t1 is not None), default=0)
    return dict(said=said, ties=joined, at=at, clock=clock, end=round(end / 1e6, 3))
