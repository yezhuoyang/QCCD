"""What the Debug panel teaches: worked examples of rules, a tutorial on real programs, and the other
words people search the rules by."""

from __future__ import annotations

#: The cookbook: worked examples that teach the rule language one pattern at a time, offered in the
#: Rules tab's "Learn to write a rule" view.  Each is (group, title, what it shows, the text).  Every
#: one of them is parsed and run on a programme by tests/test_debug_rules_library.py.
COOKBOOK = (
    ("Start here: one quantity, everywhere, always",
     "Every site holds at most one ion",
     "`forall s:sites, t:instants.` reads \"for every site s and every instant t\". After the full stop "
     "comes what must be true for each of them. `occupancy(s, t)` is a word of the language (see Words). "
     "A rule ends with `;`.",
     'assert "one ion per site":\nforall s:sites, t:instants. occupancy(s, t) <= 1;'),
    ("Start here: one quantity, everywhere, always",
     "A named site is never over its capacity",
     "Put a name in double quotes to mean the site, ion or rail of that name: \"C0\" is the site C0. "
     "Pick a name off the picture or the Watch tab.",
     'assert "C0 within capacity":\nforall t:instants. occupancy("C0", t) <= capacity("C0");'),
    ("Start here: one quantity, everywhere, always",
     "A named ion never visits a named site",
     "`!=` is \"is not\". `position(i, t)` is where ion i stands at instant t.",
     'assert "q0 stays out of C3":\nforall t:instants. position("q0", t) != "C3";'),
    ("Start here: one quantity, everywhere, always",
     "No ion ever stops in a junction",
     "`in` asks whether something belongs to a set; `not (...)` turns true into false.",
     'assert "no ion rests in a junction":\nforall i:ions, t:instants. not (position(i, t) in junctions);'),
    ("Things that happen at the same time (broadcast)",
     "Ions that move together all move the same way",
     "Two variables over the same set compare every pair. `where` keeps only the pairs you mean: here, "
     "transport operations in the same step. `motion(a)` names the waveform a needs, so equal motions "
     "mean one broadcast waveform. This is R22 without its exceptions.",
     'assert "one waveform a step":\nforall a, b:transport where simultaneous(a, b).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "...except a C2LR step, whose routes are the machine's",
     "Add conditions to `where` with `and`. `exchange(a)` is true inside a C2LR swap-or-stay step, whose "
     "crystals take the machine's own routes and may move in different directions by design.",
     'assert "one waveform a step, C2LR steps apart":\nforall a, b:transport where simultaneous(a, b) and not exchange(a).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "On a C2LR lattice, each axis moves as one",
     "`when` makes a rule apply only to some machines: on any other it \"does not apply\". "
     "`axis(a)` is \"horizontal\" or \"vertical\". This is C11.",
     'assert "each axis one waveform"\n  when c2lr_device():\nforall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b) and axis(a) = axis(b).\n  motion(a) = motion(b);'),
    ("Things that happen at the same time (broadcast)",
     "No ion does two things at once",
     "`a != b` leaves out an operation paired with itself; `disjoint(A, B)` says two sets share nothing. This is R8.",
     'assert "one thing at a time":\nforall a, b:operations where a != b and simultaneous(a, b).\n  disjoint(ions(a), ions(b));'),
    ("Things that happen at the same time (broadcast)",
     "One gate at a time in a trap",
     "`gates` is every laser gate; `site(a)` is where it happens. This is R12.",
     'assert "one gate per trap":\nforall a, b:gates where a != b and simultaneous(a, b).\n  site(a) != site(b);'),
    ("Things that happen at the same time (broadcast)",
     "A laser step reaches one chain position",
     "`laser(a)` is true of pulses, readouts and resets; `pattern(a)` is the chain position the laser "
     "must reach. Equal patterns can share one step. This is R34.",
     'assert "one position a step":\nforall a, b:operations where a != b and laser(a) and laser(b) and simultaneous(a, b).\n  pattern(a) = pattern(b);'),
    ("Things that happen at the same time (broadcast)",
     "Every step that moves ions moves them between traps",
     "A variable can range over steps too: `steps` is every instruction of the programme. `mode(k)` says "
     "whether a transport step works inside traps or between them.",
     'assert "only inter-trap transport":\nforall k:steps where is_transport(k). mode(k) = "inter";'),
    ("Only where it applies: when, implies",
     "Only on a machine with broadcast control",
     "`when` comes before the colon: if it is false for the machine, the rule does not apply rather than fail.",
     'assert "broadcast machines move one way"\n  when control() != "direct":\nforall a, b:transport where simultaneous(a, b) and not exchange(a).\n  motion(a) = motion(b);'),
    ("Only where it applies: when, implies",
     "A storage zone holds at most two ions",
     "`A implies B` is false only when A is true and B false: the bound is checked on storage zones alone.",
     'assert "storage holds two":\nforall s:sites, t:instants. zone(s) = "storage" implies occupancy(s, t) <= 2;'),
    ("Only where it applies: when, implies",
     "Two-ion gates happen only where a laser can gate",
     "`can(s, \"gate\")` asks whether site s is equipped for a gate.",
     'assert "gates where lasers are":\nforall g:two_qubit_gates. can(site(g), "gate");'),
    ("Heat and cooling",
     "Every two-ion gate starts cool",
     "A variable can range over a set that depends on another: `i:ions(g)` is each ion of gate g. "
     "`heat(i, start(g))` is its energy when the gate begins. This is R7.",
     'assert "cool gates":\nforall g:two_qubit_gates, i:ions(g).\n  heat(i, start(g)) <= heat_budget();'),
    ("Heat and cooling",
     "Every two-ion gate starts under half a quantum",
     "Your own limit in place of the machine's budget. The replay knows an ion's heat where a gate "
     "starts, so ask it there. Numbers are written plainly; comparisons are `<`, `<=`, `=`, `!=`, `>=`, `>`.",
     'assert "colder gates":\nforall g:two_qubit_gates, i:ions(g).\n  heat(i, start(g)) <= 0.5;'),
    ("Counting and existence",
     "The programme uses at most 20 ions",
     "`count(S)` is how many things set S holds. A rule need not have a `forall` at all.",
     'assert "twenty ions at most":\ncount(ions) <= 20;'),
    ("Counting and existence",
     "The programme cools at least once",
     "`coolings` is every cooling operation.",
     'assert "it cools":\ncount(coolings) >= 1;'),
    ("Counting and existence",
     "q3 is measured at some point",
     "`exists x:S. P` is true when P holds for at least one x in S.",
     'assert "q3 is read out":\nexists m:measurements. "q3" in ions(m);'),
    ("Counting and existence",
     "No junction joins more than four rails",
     "Rules about the machine itself need no instant: `degree(j)` is how many rails meet at j.",
     'assert "X junctions at most":\nforall j:junctions. degree(j) <= 4;'),
    ("Order and the circuit",
     "Each qubit's operations keep the circuit's order",
     "`circuit_ops` is the input circuit's operations; `first(c)` and `last(c)` the operations of the "
     "programme that carry c out. This is R25.",
     'assert "circuit order":\nforall c1, c2:circuit_ops where next_on_qubit(c1, c2) and performed(c1) and performed(c2).\n  end(last(c1)) <= start(first(c2));'),
    ("Order and the circuit",
     "Every two-qubit gate of the circuit runs exactly once",
     "`needs_gate(c)` is true of the circuit's two-qubit gates; `gate_count(c)` counts how many gates of the programme carry c out.",
     'assert "each gate once":\nforall c:circuit_ops where needs_gate(c). gate_count(c) = 1;'),
    ("Your own rule, named",
     "A rule with an id, a title and a note",
     "Give a rule an id and a title, and say why in `about`: the id names it in the results and on the picture.",
     'assert MINE1 "No ion stops in a junction"\n  about "Ions cross junctions; they never park there.":\nforall i:ions, t:instants. not (position(i, t) in junctions);'),
)

#: THE TUTORIAL (the user, 2026-12-01): how to write a rule, load rules, and check whether each rule is
#: right -- on real Goal 3 programs, one architecture at a time, with a good and a bad example of each
#: thing taught.  A rule is tested twice: on the program as compiled (a right rule holds there) and on
#: a copy broken on purpose in the one way the rule is there to catch (a right rule fails there, at the
#: step that was broken).  The broken copies come from `qccd.debug.faults`.
#:
#: A lesson opens a Goal 3 program of its `family` (the `point` named, else the family's first on the
#: code), judged by `set`.  Each step says something (`say`, a little Markdown), may show a rule
#: (`rule`, tagged good or bad), may point at a control (`point`, a CSS selector), may offer to do the
#: step (`do`), and moves on by itself once what it asks for is true (`expect`):
#:
#:   do      open: "good" | "broken" (+ fault)   check: "all" | "mine"   write: rule text (Your rules)
#:           tab: rules | step | ...   rview: check | find | learn | words (+ q: a search)   go: "failure" | n
#:           open_rule: an id in the results
#:   expect  open: "good" | "broken"   checked: true   fails / holds / na: [ids] (at least these)
#:           at_failure: true   step: n   tab, rview, opened: an id   wrote: text in Your rules
#:
#: A lesson never quotes a count the program decides: `{n:ID}` and `{at:ID}` in `say` are filled in
#: from the last check (how many cases of ID fail, and its first failing step), so a lesson reads
#: right on whichever Goal 3 program the site carries.
#:
#: tests/test_debug.py opens every lesson's program (where the Goal 3 inputs are on disk), makes every
#: broken copy, writes every rule and checks that every `expect` is what the checker says.
def _a(rid: str, title: str, body: str, when: str = "") -> str:
    return f'assert {rid} "{title}"' + (f"\n  when {when}" if when else "") + ":\n" + body

_BCAST = _a("BCAST", "Ions moving together move the same way",
            "forall a, b:transport where simultaneous(a, b).\n  motion(a) = motion(b);")

LESSONS = (
    {"id": "T1", "title": "Find your way around", "family": "C2LR", "code": "surface3", "point": "c2lr5x4",
     "set": "c2lr-deck",
     "blurb": "Open a Goal 3 program, step through it, and check it against its rule set.",
     "steps": [
         {"say": "This lesson opens a real Goal 3 program: the distance-3 surface code, compiled for a **C2LR** "
                 "lattice (crystals on the legs of a grid, swapped across its junctions).",
          "do": {"open": "good"}, "button": "Open the program", "expect": {"open": "good"}},
         {"say": "On the left is the machine, drawn as the Studio draws it but **view only**: nothing can be edited "
                 "here. Beside it, the **Program** column lists every instruction, and the one at this step is "
                 "highlighted.", "point": "#dbgStage"},
         {"say": "The **step bar** moves through the program: the arrows step once (so do the arrow keys), or type "
                 "a step number. Go to step 5.", "point": ".q-tp", "do": {"go": 5}, "expect": {"step": 5}},
         {"say": "The **Rules** tab is what this page is for. It has chosen the rule set this program was judged by "
                 "on the leaderboard: `c2lr-deck`, C2LR's own rules plus the rules every machine keeps. Press "
                 "**Check all**.", "point": "#rCheck", "do": {"tab": "rules", "check": "all"},
          "expect": {"checked": True}},
         {"say": "Every rule has a verdict: **holds**, **fails**, or **does not apply** (a rule about another kind "
                 "of machine). Open **C11** to read it: what it means, then the formula the checker runs, its words "
                 "coloured.", "point": "#pRules .q-rl", "do": {"open_rule": "C11"}, "expect": {"opened": "C11"}},
         {"say": "Where a rule fails, its failures are crossed out in red on the picture at the step they happen, "
                 "the timeline under the picture turns red there, and **failure ▶** jumps to the next one. This "
                 "program keeps every rule; the next lessons break copies of programs on purpose. **This step** "
                 "tells you everything about the step you are on.", "point": "[data-tab=step]",
          "do": {"tab": "step"}, "expect": {"tab": "step"}},
     ]},
    {"id": "T2", "title": "Your first rule, and how to test a rule", "family": "C2LR", "code": "surface3",
     "point": "c2lr5x4", "set": "c2lr-deck",
     "blurb": "Write a rule, see it fail on a good program, and find out why the rule was wrong.",
     "steps": [
         {"say": "Open the C2LR program again (or keep it open).", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "A rule is one statement that must be true of the whole program. A natural first one: *a site "
                 "never holds more than one ion*. `forall s:sites, t:instants.` reads \"for every site s and every "
                 "instant t\"; after the full stop comes what must be true. Put it in **Your rules** and check it.",
          "rule": _a("ONE", "A site holds one crystal at most",
                     "forall s:sites, t:instants. occupancy(s, t) <= 1;"), "tag": "a rule to test",
          "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["ONE"]}},
         {"say": "It **fails**: {n:ONE} times, first at step {at:ONE}. Is the program wrong, or the rule? Press "
                 "**failure ▶** to see the first one.", "point": "#dNextFail", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "A leg holds two crystals here, on purpose: in a swap-or-stay step a crystal enters its partner's "
                 "leg, and leaves again by the same kind of step (rule **C1**). The program is right and **the rule "
                 "is wrong**: it promises more than the machine does. That is the first test of any rule: on a good "
                 "program, it must hold.", "tag": "a bad rule"},
         {"say": "Fix it with the word `entered(s, t)`: true while a leg holds a crystal that entered it by a "
                 "swap-or-stay step. `or` joins the two cases.",
          "rule": _a("ONE", "A site holds one crystal, or two between an enter and its exit",
                     "forall s:sites, t:instants. occupancy(s, t) <= 1 or entered(s, t);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ONE"]}},
         {"say": "Mistakes in a rule's words are caught as you type: a word the language does not have is "
                 "underlined in red. Try writing `ocupancy` in the editor. **Words** lists every word there is, "
                 "with what it means.", "point": "#rAs", "do": {"rview": "words", "q": "occupancy"},
          "expect": {"rview": "words"}},
     ]},
    {"id": "T3", "title": "Broadcasting: one waveform for every ion that moves", "family": "Grid", "code": "surface3",
     "point": "grid5x4", "set": "grid-deck",
     "blurb": "Write the broadcasting rule, and watch it catch two transport steps run as one.",
     "steps": [
         {"say": "Most QCCD machines are driven by **broadcast** control: a few waveforms are wired to many "
                 "electrodes, so every ion that moves in a step must make the same motion. This lesson opens the "
                 "surface code compiled for the QCCD **Grid**.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Write the rule yourself: for every two transport operations `a` and `b` in the same step, their "
                 "motions are equal. Two variables over one set compare every pair; `where` keeps only the pairs "
                 "you mean.", "rule": _BCAST, "tag": "a rule to test", "do": {"write": "rule", "check": "mine"},
          "expect": {"holds": ["BCAST"]}},
         {"say": "It holds. But a rule that holds proves little until you have seen it **fail on a program that "
                 "breaks it**. Make a broken copy: this program with two transport steps run as one, the mistake a "
                 "compiler makes when it parallelizes too eagerly.", "do": {"open": "broken", "fault": "broadcast"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "The broken copy is open (its name says so at the top). Check your rule on it.",
          "do": {"check": "mine"}, "expect": {"fails": ["BCAST"]}, "tag": "a bad program"},
         {"say": "It fails once, at the step that was merged. Jump there with **failure ▶**: the red crosses mark "
                 "the ions whose motions differ, and **This step** says what each did.", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "Your rule is the website's **R22**. Check the whole rule set: R22 fails too, at the same step. "
                 "The broken copy differs from the good program in this one way, so this is the rule that catches it.",
          "do": {"check": "all"}, "expect": {"fails": ["R22", "BCAST"]}},
         {"say": "R22 as the website writes it has two more conditions: `same_broadcast(a, b)` (a machine built in "
                 "layers has a broadcast per layer) and `not exchange(a)`, which the next lesson explains. Read it "
                 "in the **Library**.", "do": {"rview": "find", "q": "R22"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T4", "title": "Broadcasting on C2LR: one waveform per axis, and laser positions", "family": "C2LR",
     "code": "surface3", "point": "c2lr5x4", "set": "c2lr-deck",
     "blurb": "Why R22 leaves swap-or-stay steps out, the rule that judges them instead, and a broken copy for R34.",
     "steps": [
         {"say": "Open the C2LR program.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Read **R22** in the Library. It judges every pair of moving ions `where ... and not exchange(a)`: "
                 "it leaves out the **swap-or-stay** steps, in which crystals cross their junctions into partner legs and "
                 "may move in different directions by design, all played by one shared junction waveform. A rule "
                 "with no such exception would be wrong for C2LR: it would refuse what the machine is built to do.",
          "do": {"rview": "find", "q": "R22"}, "expect": {"rview": "find"}},
         {"say": "Left out by R22 does not mean unjudged. On C2LR the horizontal legs share one set of waveforms and "
                 "the vertical legs another, so within each **axis** the motion is one. That is **C11**; write it "
                 "with the word `axis(a)`, and check it.",
          "rule": _a("AXIS", "Each axis moves as one",
                     "forall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b)\n"
                     "    and axis(a) = axis(b).\n  motion(a) = motion(b);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["AXIS"]}},
         {"say": "R22 and C11 together judge every transport step of a C2LR program: the plain ones and the "
                 "exchanges. Lasers broadcast too: a laser step reaches one **position in a chain** at a time "
                 "(**R34**). Make a broken copy where two pulse steps at different chain positions run as one.",
          "do": {"open": "broken", "fault": "positions"}, "button": "Make the broken copy",
          "expect": {"open": "broken"}},
         {"say": "Check the deck on it: **R34** fails, at step {at:R34}, the merged step.", "do": {"check": "all"},
          "expect": {"fails": ["R34"]}, "tag": "a bad program"},
         {"say": "Press **failure ▶** and look at the crystals pulsed together: two positions of their chains in "
                 "one laser step.", "do": {"go": "failure"}, "expect": {"at_failure": True}},
     ]},
    {"id": "T5", "title": "WISE: odd-even swaps", "family": "WISE", "code": "surface3", "point": "wise_h3_3x3",
     "set": "wise",
     "blurb": "The parity rule W2: a rule that says too much, the right one, and the broken copy it catches.",
     "steps": [
         {"say": "WISE sorts its ions by **odd-even transposition**: along a row, neighbouring gate zones swap their "
                 "ions. All odd zones share one set of DACs and all even zones another, so a sorting step uses **one "
                 "parity across the chip**: every (0,1), (2,3), ... pair, or every (1,2), (3,4), ... pair, never a "
                 "mix. That is rule **W2**.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Find it in the **Library**: search *odd even*.", "point": "#rQ",
          "do": {"rview": "find", "q": "odd even"}, "expect": {"rview": "find"}},
         {"say": "W2 is written with the word `one_parity(k)`: whether step `k` plays one kind of pair at one "
                 "parity. Here is how it is usually first written:",
          "rule": _a("PAR", "Every step is one parity", "forall k:steps. one_parity(k);"), "tag": "a rule to test",
          "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["PAR"]}},
         {"say": "It fails {n:PAR} times, first at step {at:PAR}. Go there: that step moves no ion (a gate, a "
                 "cooling or a readout), and a step that moves no ion has no parity. The rule must say where it "
                 "applies.", "do": {"go": "failure"},
          "expect": {"at_failure": True}, "tag": "a bad rule"},
         {"say": "Add `where is_transport(k)`: only the steps that move ions.",
          "rule": _a("PAR", "A step that moves ions is one parity",
                     "forall k:steps where is_transport(k). one_parity(k);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["PAR"]}},
         {"say": "Now test it the other way: a broken copy where a step of even pairs and a step of odd pairs "
                 "run as one.", "do": {"open": "broken", "fault": "parity"}, "button": "Make the broken copy",
          "expect": {"open": "broken"}},
         {"say": "Check your rule and the whole WISE set together.", "do": {"check": "all"},
          "expect": {"fails": ["W2", "PAR"]}, "tag": "a bad program"},
         {"say": "Both fail, at step {at:W2}, the merged step. Jump there: some of its pairs start at an even zone "
                 "and some at an odd one.", "do": {"go": "failure"}, "expect": {"at_failure": True}},
         {"say": "No step lets two ions trade zones: they would pass each other. A pair trades by a merge half, a "
                 "**swap instruction** (a physical swap, 200 µs and 2 quanta on each ion) and a split half, each a "
                 "line of the program. **R44**, in every rule set, refuses any step that carries one ion past another. "
                 "Read R44 in the Library.",
          "do": {"rview": "find", "q": "R44"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T6", "title": "WISE: one gate, one angle, a layer", "family": "WISE", "code": "surface3",
     "point": "wise_h3_3x3", "set": "wise",
     "blurb": "A rule that holds on a broken program is not testing what you think.",
     "steps": [
         {"say": "Lasers are broadcast too: on WISE a gate layer plays **one gate at one angle** across the chip "
                 "(**W10**), the word `one_kind(k)`. Open the WISE program.", "do": {"open": "good"},
          "expect": {"open": "good"}},
         {"say": "Suppose you copy the `where` from the last lesson without thinking:",
          "rule": _a("ANGLE", "One gate, one angle, a step",
                     "forall k:steps where is_transport(k). one_kind(k);"),
          "tag": "a rule to test", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ANGLE"]}},
         {"say": "It holds. Now break the program: one pulse of a rotation layer at another angle (the next "
                 "layer's), as if part of two layers had been run as one.",
          "do": {"open": "broken", "fault": "angles"}, "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check your rule on the broken copy.", "do": {"check": "mine"}, "expect": {"holds": ["ANGLE"]}},
         {"say": "It **still holds**, on a program that breaks it. A rule that cannot fail on the broken copy is not "
                 "testing what you think: this one looks only at transport steps, and the fault is in a gate step.",
          "tag": "a bad rule"},
         {"say": "Judge every step:",
          "rule": _a("ANGLE", "One gate, one angle, a step", "forall k:steps. one_kind(k);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "all"}, "expect": {"fails": ["ANGLE", "W10"]}},
         {"say": "Now your rule and **W10** both fail, at step {at:W10}, the layer that was broken. Jump there.",
          "do": {"go": "failure"},
          "expect": {"at_failure": True}},
     ]},
    {"id": "T7", "title": "Cyclone: the in-chain swap", "family": "Cyclone", "code": "surface3",
     "point": "cyclone8_n3", "set": "cyclone-deck",
     "blurb": "Ion swapping, the subtlest rule: a rule that never judges anything, and one that does.",
     "steps": [
         {"say": "A **Cyclone** machine is one ring of traps: the data ions stay and the ancillas rotate round the "
                 "ring in lockstep (**Y2**, **Y3**). An ion can leave a chain only from its end, so an ancilla that "
                 "stands *inside* its trap's chain is first brought to the end it leaves by, one neighbour at a "
                 "time: the **in-chain swap**, a physical swap of two ions (200 µs and 2 quanta in Goal 3's table). "
                 "The program says each one: a `swap` instruction, with the two chain positions it exchanges.",
          "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "An old rule of the website seems to say just this: **R14**, *a split takes the ion at the end of "
                 "its chain, or pays to reorder*. Write it and check it.",
          "rule": _a("ENDS", "A split takes the ion at the end of its chain, or pays to reorder",
                     "forall m:splits. at_chain_end(m) or swap_paid(m);"),
          "tag": "a rule to test", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["ENDS"]}},
         {"say": "It holds. Now break the program: leave out one of its swaps, so an ancilla leaves from the middle "
                 "of its chain.", "do": {"open": "broken", "fault": "unpaid"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check the rule on the broken copy.", "do": {"check": "mine"}, "expect": {"holds": ["ENDS"]}},
         {"say": "It **still holds**. It ranges over `splits`, and on Cyclone a rotation is never a split: the set is "
                 "empty, and a rule about every member of an empty set holds without looking at anything. Confirm "
                 "it:", "rule": _a("NOSPLIT", "Cyclone has no splits", "count(splits) = 0;"), "tag": "a bad rule",
          "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["NOSPLIT"]}},
         {"say": "The word that sees the chain is `from_inside(o)`: whether a transport operation carries its ion out "
                 "of its chain past an ion that stays.",
          "rule": _a("INSIDE", "An ancilla leaves from the end of its chain",
                     "forall o:transport. not from_inside(o);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"fails": ["INSIDE"]}},
         {"say": "{n:INSIDE} ancilla moves leave from inside their chains, at step {at:INSIDE}: the rotation whose "
                 "swap was left out. Jump there.",
          "do": {"go": "failure"}, "expect": {"at_failure": True}, "tag": "a bad program"},
         {"say": "Every rule set carries your rule as **R42**, a core rule of every machine since 2026-12-03 (before "
                 "that, only Cyclone's set had it, as Y7, and only for rotations). Check the whole set on the broken "
                 "copy: R42 fails beside your rule. A rule set can have gaps; your own rules find them.",
          "do": {"check": "all"}, "expect": {"fails": ["INSIDE", "R42"]}},
         {"say": "Last, the good program: your rule holds there, because the compiler wrote every swap an ancilla "
                 "needs before it leaves.", "do": {"open": "good", "check": "mine"},
          "button": "Open the good program and check", "expect": {"open": "good", "holds": ["INSIDE"]}},
     ]},
    {"id": "T8", "title": "Conveyor and Helios: loops that turn as one", "family": "Conveyor", "code": "surface3",
     "point": "conveyor10_2L", "set": "conveyor-deck",
     "blurb": "Loop rules, and why one rule is never the whole check.",
     "steps": [
         {"say": "A **conveyor** is a loop of slots driven as one waveform: when a step carries an ion along a loop, "
                 "every ion on that loop is carried the same way (**R39**). Along any loop, ions moving in one step "
                 "move in one direction (**R11**).", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "Write R11 with the words for hops: `loop(a)` is the loop a hop runs along (or `none`), `shift(a)` "
                 "how many slots it moves, with a sign for the direction.",
          "rule": _a("LOOP", "Along a loop, one direction a step",
                     "forall a, b:hops where simultaneous(a, b) and loop(a) = loop(b) and loop(a) != none.\n"
                     "  shift(a) = shift(b);"),
          "tag": "a good rule", "do": {"write": "rule", "check": "mine"}, "expect": {"holds": ["LOOP"]}},
         {"say": "Break the program: two transport steps run as one.", "do": {"open": "broken", "fault": "broadcast"},
          "button": "Make the broken copy", "expect": {"open": "broken"}},
         {"say": "Check the whole set and your rule.", "do": {"check": "all"}, "expect": {"fails": ["R22"]},
          "tag": "a bad program"},
         {"say": "**R22** catches it, at step {at:R22}. Your loop rule judges only hops along a loop, and the merged "
                 "steps carried ions between the loop and its docks: every rule covers its own part of the machine, "
                 "so check the whole set, never one rule alone.", "do": {"go": "failure"},
          "expect": {"at_failure": True}},
         {"say": "One of this set's rules came from a reader of this page. **R43** (Ke Sun, 2026-12-03): a dock's "
                 "lasers are fixed, and the ions line up with them only when the dock is full, so a gate plays only "
                 "in a *full* dock. The compiler sizes each dock for what it holds when a gate runs, a data trap's "
                 "data and the one ancilla visiting it, and fills a short dock with spare ions that take part in no "
                 "gate. Open the good program and check the set: R43 holds.",
          "do": {"open": "good", "check": "all"}, "button": "Open the good program and check",
          "expect": {"open": "good", "holds": ["R43"]}},
         {"say": "**Helios** has a storage ring that rotates the same way under broadcast control (**HL4**). Its "
                 "Goal 3 programs are long, thousands of steps: open one from **Programs** (Goal 3, Helios) and check "
                 "`helios-deck`; the first check there takes a minute or two.",
          "do": {"rview": "find", "q": "HL4"}, "expect": {"rview": "find"}},
     ]},
    {"id": "T9", "title": "Load a rule file, and check many rules at once", "family": "WISE", "code": "surface3",
     "point": "wise_h3_3x3", "set": "wise",
     "blurb": "Keep your rules in a file, load them, give each a `when`, and read every verdict.",
     "steps": [
         {"say": "Rules can live in a file (`.rules`, plain text): every rule an `assert`, one after another. Open the "
                 "WISE program.", "do": {"open": "good"}, "expect": {"open": "good"}},
         {"say": "**Load…** in Your rules reads a file from your computer. Or let this lesson put in every rule the "
                 "tutorial wrote. A rule about one kind of machine carries `when`: on any other machine it *does "
                 "not apply* instead of failing for the wrong reason.",
          "rule": "\n\n".join([
              _a("ONE", "A site holds one crystal, or two between an enter and its exit",
                 "forall s:sites, t:instants. occupancy(s, t) <= 1 or entered(s, t);", "c2lr_device()"),
              _a("AXIS", "Each axis moves as one",
                 "forall a, b:transport where simultaneous(a, b) and exchange(a) and exchange(b)\n"
                 "    and axis(a) = axis(b).\n  motion(a) = motion(b);", "c2lr_device()"),
              _a("PAR", "A step that moves ions is one parity",
                 "forall k:steps where is_transport(k). one_parity(k);", "wise_device()"),
              _a("ANGLE", "One gate, one angle, a step", "forall k:steps. one_kind(k);", "wise_device()"),
              _a("INSIDE", "An ancilla leaves from the end of its chain",
                 "forall o:transport. not from_inside(o);", "cyclone_device()"),
              _a("LOOP", "Along a loop, one direction a step",
                 "forall a, b:hops where simultaneous(a, b) and loop(a) = loop(b) and loop(a) != none.\n"
                 "  shift(a) = shift(b);")]),
          "tag": "a rule file", "do": {"write": "rule"}, "button": "Put them in Your rules",
          "expect": {"wrote": "INSIDE"}},
         {"say": "Press **Check all**: the program's own rule set and every rule of yours, each with its own verdict. "
                 "Here PAR, ANGLE and LOOP hold, and the C2LR and Cyclone rules do not apply.",
          "do": {"check": "all"}, "expect": {"holds": ["PAR", "ANGLE", "LOOP"], "na": ["ONE", "AXIS", "INSIDE"]}},
         {"say": "The chips above the results show only the rules that fail, hold or do not apply; the box beside "
                 "them filters by words. **Save** keeps your rules as a file, and a link from **Report** reopens "
                 "this page with them.", "point": "#rSave"},
     ]},
)

#: what a reader might type for what the rules call something else (the search reads these too)
SYNONYMS = {
    "direction": ["motion", "way", "waveform", "broadcast"],
    "parallel": ["simultaneous", "broadcast", "together", "same time"],
    "broadcast": ["waveform", "simultaneous"],
    "collision": ["occupancy", "capacity", "pass"], "crash": ["occupancy", "capacity"],
    "temperature": ["heat", "cool", "quanta"], "hot": ["heat"], "cold": ["cool", "heat"],
    "laser": ["pulse", "gate", "position", "chain"], "swap": ["exchange", "swap-or-stay", "switched"],
    "order": ["circuit", "next_on_qubit"], "trap": ["site", "zone"], "zone": ["site", "trap"],
    "ring": ["loop", "cyclone"], "loop": ["ring", "conveyor"], "junction": ["crossing"],
    "speed": ["time", "duration"], "time": ["duration", "instant", "clock"],
}

#: what people call a rule when they look for it, beyond its own words (the search reads these first)
ALIASES = {
    "R22": "broadcast broadcasting same direction parallel ions move together one waveform same way",
    "C11": "broadcast broadcasting same direction parallel axis horizontal vertical",
    "R11": "loop ring rotate one way",
    "R4d": "broadcast channel dac switch",
    "R8": "parallel at once two things",
    "R12": "parallel two gates one trap",
    "R34": "broadcast laser chain position same position parallel pulses",
    "W2": "odd even odd-even parity transposition sort broadcast",
    "W10": "broadcast one angle gate layer",
    "Y3": "broadcast lockstep same direction ring",
    "R39": "broadcast conveyor loop same direction",
    "R40": "conveyor ring loop corner bend turn trapping zone site",
    "R41": "conveyor gate dock ring loop laser where gates run",
    "R5": "pass overtake cross collision",
    "R2": "junction collision two ions",
    "R1": "capacity collision too many ions",
    "R7": "cool cooling temperature hot",
    "R25": "order reorder sequence",
}
