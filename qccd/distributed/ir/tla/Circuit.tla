------------------------------ MODULE Circuit ------------------------------
(* A quantum circuit as an abstract specification: which gate may be done when.  Two gates that   *)
(* share a qubit keep the order of the listing, except where both only read it: then their order  *)
(* has no meaning, as for two readers of one variable.                                             *)
CONSTANTS Gates,        \* the numbers of the gates
          Before        \* Before[g]: the gates that g has to wait for
VARIABLE done           \* the gates done so far

Init == done = {}
Next == LET now == done IN
          \E g \in Gates \ now : Before[g] \subseteq now /\ done' = now \cup {g}
Spec == Init /\ [][Next]_done /\ WF_done(Next)
=============================================================================
