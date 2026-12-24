---------------------------- MODULE Distributed ----------------------------
(* The programs of all units and links as one concurrent machine: Init /\ [][Next]_vars /\ WF.     *)
(* It is the machine of `lean/Machine.lean` without the ions' quantum state.  Lean proves what     *)
(* holds for every case it accepts; TLC goes through every interleaving of one case.  A failed     *)
(* attempt of a factory changes no variable here: it is a stuttering step.                         *)
EXTENDS Naturals, Sequences, FiniteSets, TLC
CONSTANTS Proc,         \* the units and the links
          Prog,         \* Prog[p]: the statements of p, records with a field "op"
          Gates, Before \* the distributed circuit (module Circuit)
VARIABLES pc,           \* pc[p]: the statement p does next
          made,         \* the pairs heralded and delivered
          msgs,         \* the messages sent; none is ever taken back
          freed         \* <<pair, port>>: the port was emptied of its half of the pair
vars == <<pc, made, msgs, freed>>

Statements == UNION {{<<p, k>> : k \in DOMAIN Prog[p]} : p \in Proc}
Makes == TLCEval({Prog[x[1]][x[2]] : x \in {x \in Statements : Prog[x[1]][x[2]].op = "make"}})
Ports == TLCEval(UNION {m.ports : m \in Makes})

Init == /\ pc = [p \in Proc |-> 1]
        /\ made = {} /\ msgs = {} /\ freed = {}

(* A pair waits until every pair with a lower ticket has left the ports it needs and has been       *)
(* heralded on the lines it needs: the queue of "Time, Clocks, and the Ordering of Events".         *)
Turn(s) == \A m \in Makes : m.ticket < s.ticket =>
              /\ \A x \in m.ports \cap s.ports : <<m.pair, x>> \in freed
              /\ m.lines \cap s.lines # {} => m.pair \in made

Ready(p, s) == CASE s.op = "make"    -> Turn(s)
                 [] s.op = "receive" -> s.pair \in made
                 [] s.op = "await"   -> <<s.bit, p>> \in msgs
                 [] OTHER            -> TRUE

Do(p) == /\ pc[p] <= Len(Prog[p])
         /\ LET s == Prog[p][pc[p]] IN
              /\ Ready(p, s)
              /\ pc' = [pc EXCEPT ![p] = @ + 1]
              /\ made' = IF s.op = "make" THEN made \cup {s.pair} ELSE made
              /\ msgs' = IF s.op = "send" THEN msgs \cup {<<s.bit, s.to>>} ELSE msgs
              /\ freed' = IF s.op = "reset" THEN freed \cup {<<s.pair, s.port>>} ELSE freed

Finished == \A p \in Proc : pc[p] = Len(Prog[p]) + 1
Next == \E p \in Proc : Do(p)
Spec == Init /\ [][Next]_vars /\ \A p \in Proc : WF_vars(Do(p))

-----------------------------------------------------------------------------
(* Safety *)
Kept(x) == {m.pair : m \in {m \in Makes : x \in m.ports /\ m.pair \in made /\ <<m.pair, x>> \notin freed}}
OneIon == \A x \in Ports : Cardinality(Kept(x)) <= 1
NoGuessing == \A p \in Proc : pc[p] > 1 =>                    \* the correction that p has just done
                LET s == Prog[p][pc[p] - 1] IN s.op = "gate" /\ s.needs # <<>> => <<s.needs, p>> \in msgs
NeverStuck == Finished \/ \E p \in Proc : ENABLED Do(p)

(* Liveness *)
Terminates == <>[]Finished

(* The machine implements the circuit: a refinement mapping, the gates done so far. *)
Place == TLCEval([g \in Gates |-> CHOOSE x \in Statements : LET s == Prog[x[1]][x[2]] IN s.op = "gate" /\ s.gate = g])
Circ == INSTANCE Circuit WITH done <- {g \in Gates : pc[Place[g][1]] > Place[g][2]}
ImplementsCircuit == Circ!Spec
=============================================================================
