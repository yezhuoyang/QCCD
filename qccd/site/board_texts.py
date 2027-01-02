"""What each board's chart page says about itself, and the measures it adds to the chart.

    about(task, rows)       the `chartpage.Board` of a task (tasks/<id>/task.json) for the rows shown
    memory(release, rows)   the same of a memory experiment's release

Every count and name in a text is read off the rows or the release, so a text cannot claim what the
board does not show.  There are three kinds of board: one round of a code (`_round`), a memory
experiment ranked by its logical error rate (`memory`), and the [[144,12,12]] code's (`_bb144`).
"""
from __future__ import annotations

import html
from typing import Mapping, Sequence

from ..arch.template import template_doc
from ..qec import reproduce as repro
from ..workspace.tasks import FIXED_BLOCKS, find_release, physics_mismatch
from .chartpage import Board, ranked

__all__ = ["about", "memory"]

Rows = Sequence[Mapping]

#: how to read the chart, after what each board says of itself
HOW = (" Each dot is a design; pick what to rank by, click a dot for its numbers and the steps in the design tool "
       "where each claim can be checked.")


def about(task: Mapping, rows: Rows) -> Board:
    if task["id"] == "bb144":
        return _bb144(rows)
    return memory(find_release(task["release"]), rows) if task.get("qec") else _round(task["title"])


def _round(code: str) -> Board:
    return Board(title=f"{code} on QCCD — every architecture, ranked",
                 subtitle=f"One syndrome-extraction round of the {code} compiled onto every architecture, "
                          "shipped and from the study's families; the circuit checked in stim to measure exactly the "
                          "code's stabilizers, every program checked against the 20 rules and, where it passed, by the "
                          "proved Lean checker (R10)." + HOW)


# --------------------------------------------------------------------------- memory experiments

#: the chart shows rates in units of 1e-4
RATES = (
    " {k:'ler_round_1e4', name:'Logical error rate per round (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_round_lo_1e4', name:'Logical error rate per round — 95% low (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_round_hi_1e4', name:'Logical error rate per round — 95% high (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'ler_shot_1e4', name:'Logical error rate per shot (×10⁻⁴)', unit:'', better:'low', nd:3},\n"
    " {k:'noise_total', name:'Noise — expected errors in the circuit', unit:'', better:'low', nd:4},\n"
    " {k:'noise_ms', name:'Noise — from two-qubit gates', unit:'', better:'low', nd:4},\n"
    " {k:'noise_heating', name:'Noise — from transport heating', unit:'', better:'low', nd:4},\n"
    " {k:'noise_chain', name:'Noise — from chain length', unit:'', better:'low', nd:4},\n"
    " {k:'noise_idle', name:'Noise — from waiting (the lines priced by elapsed time)', unit:'', better:'low', nd:4},\n"
    " {k:'nbar_max', name:'Heating — highest n̄ at a gate', unit:'quanta', better:'low', nd:3},\n")


def memory(release, rows: Rows) -> Board:
    graded, time = release.manifest["qec"], _time_of(release)
    budget = graded["ler"]
    compiler = "the baseline C2LR router" if release.manifest.get("track") == "c2lr" else "the reference compiler"
    own = physics_mismatch({b: template_doc().get(b) for b in FIXED_BLOCKS}, release)
    physics = ("the board's own physics, which every design is entered with" if own
               else "each machine's own physics")
    sampled = [r["ler"]["errors"] for r in rows if r.get("ler") and ranked(r)]
    return Board(
        title=f"{release.title} on QCCD — every design, ranked",
        subtitle=f"{release.manifest.get('description', '')} Every design ran the same experiment, compiled by "
                 f"{compiler}; its hardware program was turned into a noisy stim circuit by the noise model "
                 f"{graded['noise']} (a text, on the Evaluation page) read over {physics}, and sampled "
                 f"(up to {int(budget['max_shots']):,} shots or {int(budget['max_errors'])} logical "
                 f"errors, fixed seed) and decoded by {repro.decoder_label(None, budget)}. Ranked by the logical error rate "
                 "per round, lower is better; click a dot to watch the ions and read the stim program that was "
                 "sampled, and Download and reproduce for the files and scripts behind its number."
                 + (" At this budget the designs give at most a few logical errors each, so their 95% intervals "
                    "overlap: the order among them is not significant." if sampled and max(sampled) < 20 else "") + HOW,
        rank_by="ler_round_1e4",
        # a board timed on a table of its own names that time too
        metrics=RATES + ("" if time in ("T_jones", "T_transport") else
                         f" {{k:'{time}', name:'Total running time — {time[2:]} table', unit:'ms', better:'low', log:true}},\n"),
        columns=("ler_round_1e4", "ler_round_lo_1e4", "ler_round_hi_1e4", "noise_heating", "nbar_max", time),
        budget=budget)


def _time_of(release) -> str:
    """The number a board's round time is reported under: its rank table's."""
    table = release.manifest["physics"].get("rank_table", "qccdsim_jones")
    return "T_" + repro.TABLE_TAGS.get(table, table)


# --------------------------------------------------------------------------- the [[144,12,12]] code

#: the name a dot of this board wears: short, and distinct between designs
BB144_NAMES = {
    "ring146_h2_d144": "ring(146,2,144) junction",
    "ring145_h3_d144": "ring(145,3,144) junction",
    "ring144_h4_d144": "ring(144,4,144) junction",
    "ring218_h2_d144": "ring(218,2,144) junction",
    "cyc148_h2": "ring(148,2,0) 4-ion traps",
    "cyc148_h3": "ring(148,3,0) 4-ion traps",
    "cyc120_h2": "ring(120,2,0) 4-ion traps",
    "cyc100_h2": "ring(100,2,0) 4-ion traps",
    "grid13x13": "grid13x13",
    "ring146_h2_d72": "ring(146,2,72) junction",
    "cyc76_h2": "ring(76,2,0) 4-ion traps",
    "racetrack150": "racetrack(150)",
    "sandwich72_L3": "sandwich(72) on 3 layers",
    "sandwich72_L2": "sandwich(72) on 2 layers",
    "sandwich72_L1": "sandwich(72) in a plane",
}

_NUMBER = {1: "One", 2: "Two", 3: "Three"}


def _bb144(rows: Rows) -> Board:
    whole = any(r.get("restricted") for r in rows)
    return Board(title="BB [[144,12,12]] on QCCD — Bravyi's syndrome round, every design ranked",
                 subtitle="One syndrome round of the [[144,12,12]] bivariate-bicycle code in Bravyi et al.'s "
                          "schedule (release bb144@2), on every design our compiler serves today"
                          + (", and on one machine that has a router of its own." if whole else ".") + HOW,
                 intro=_bb144_intro(rows), names=BB144_NAMES)


def _bb144_intro(rows: Rows) -> str:
    """The board's account of itself, above the plot: what is compiled, what is ranked, and
    which shapes do not compile yet.  Every count and name is read off the rows."""
    ok = [r for r in rows if r.get("status") == "ok"]
    compiled = [r for r in ok if r.get("prefix")]
    listed = [r for r in compiled if ranked(r)]
    refused = [r for r in ok if not r.get("prefix")]
    kept = [r for r in compiled if (r.get("numbers") or {}).get("order_violations") == 0]
    lean = [r for r in compiled if (r.get("numbers") or {}).get("r10") is True]
    fams = sorted({r.get("family") for r in listed})
    words = {"ring + docks": "rings with a dock for every check, which rigid rotation serves",
             "loop without docks": "loops without docks whose traps hold four ions, which the general "
                                   "router serves",
             "conveyor sandwich": "the conveyor sandwich on three layers, on two and in a plane, which "
                                  "its own router serves"}
    own = [r for r in compiled if (r.get("numbers") or {}).get("engine") == "conveyor"]
    theirs = ("" if not own else
              f" {_NUMBER.get(len(own), len(own))} of them, the conveyor sandwich's, come from a router written for that one "
              "machine instead (its data ions stand still and its check ions ride two conveyor loops); "
              "it keeps the same order and writes the same certificate, and its machines may be built "
              "in layers, each layer with a broadcast of its own.")
    # the released compiler, as the rows name it
    qccdc = sorted({r["compiled"]["compiler"] for r in compiled if "compiler" in (r.get("compiled") or {})})
    more = len(compiled) - len(listed)
    out = [
        "<p><b>What is compiled.</b> Bravyi et al.'s depth-8 round (Fig. 5 of arXiv:2308.07915) as "
        "published: one ancilla per check, so 144 data ions and 144 check ions, 288 in all, and its 864 "
        "CNOTs in the schedule's order. Every programme here was compiled from that circuit"
        + (f", {len(compiled) - len(own)} of them" if own else "") + " by the "
        f"released compiler, qccdc {', '.join(qccdc)}, which keeps each qubit's gates in the circuit's order; the "
        f"checker confirms it on {len(kept)} of {len(compiled)}: no operation starts before the one "
        "before it on the same qubit has finished." + theirs + " Cooling is inserted where the heating model needs "
        "it, the one change the release allows, and R10 is decided by the proved Lean checker and the "
        f"stabilizer tableau (passed on {len(lean)} of {len(compiled)}).</p>",
        f"<p><b>What is ranked.</b> {len(listed)} {'design' if len(listed) == 1 else 'designs'} whose programme passes every "
        "rule on the replay and whose machine fits the task's hardware budget"
        + (": " + "; ".join(html.escape(words.get(f, f)) for f in fams) if fams else "")
        + ". " + _fastest(listed) + "Pick a measure to rank by, and click a dot for its numbers and the "
        "steps where each claim can be checked."
        + (f" {more} {'more design runs' if more == 1 else 'more designs run'} the round but "
           f"{'breaks a rule or needs' if more == 1 else 'break a rule or need'} "
           "more hardware than the task allows: listed under Disqualified, below, never ranked."
           if more else "") + "</p>",
    ]
    if refused:
        names = ", ".join(_name(r) for r in refused)
        out.append(f"<p><b>What does not compile yet.</b> {names}: our compiler does not compile "
                   f"{'it' if len(refused) == 1 else 'them'} within the release's 30 minutes, and "
                   f"{'its page gives' if len(refused) == 1 else 'each one&rsquo;s page gives'} the "
                   f"compiler's own reason. {'It is' if len(refused) == 1 else 'They are'} listed as "
                   "refused, at the right of the plot, and never ranked; the router work for these "
                   "shapes is a separate follow-up.</p>")
    return "".join(out)


def _name(row: Mapping) -> str:
    return html.escape(BB144_NAMES.get(row["key"], row["title"]))


def _fastest(listed: Rows) -> str:
    """The fastest ranked round on the jones table, and each family's fastest, read off the rows."""
    timed = [r for r in listed if isinstance((r.get("numbers") or {}).get("T_jones"), (int, float))]
    if not timed:
        return ""
    def fastest(rs):   # every design at the least time: a tie is said as one
        lo = min(r["numbers"]["T_jones"] for r in rs)
        tied = [r for r in rs if abs(r["numbers"]["T_jones"] - lo) < 1e-6]
        return " and ".join(_name(r) for r in tied) + f", {tied[0]['numbers']['T_jones']:,.1f} ms", tied[0]
    words, best = fastest(timed)
    out = f"The fastest round on the jones table: {words}"
    for fam in sorted({r.get("family") for r in timed} - {best.get("family")}):
        out += f"; among the {html.escape(fam)} designs, " + fastest([r for r in timed if r.get("family") == fam])[0]
    return out + ". "
