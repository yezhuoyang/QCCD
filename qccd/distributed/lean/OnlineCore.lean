import Lean.Data.Json

namespace QCCD.Distributed.Online
open Lean

structure Stage where
  issue : List Nat
  watch : Option Nat
  zero : Nat := 0
  one : Nat := 0
  deriving FromJson

structure Reply where
  watch : Nat
  bit : Bool
  deriving FromJson

def next (s : Stage) (r : Reply) : Option Nat :=
  if s.watch == some r.watch then some (if r.bit then s.one else s.zero) else none

/-- Stages posted after a prefix of tagged device completions. An unavailable or mismatched
completion cannot advance the controller. Stage indices name both the commands and the wait. -/
def visit (table : Array Stage) (i : Nat) : List Reply → List Nat
  | [] => [i]
  | r :: rs => i :: (match table[i]?.bind (next · r) with
    | some j => visit table j rs
    | none => [])

/-- Every extension of a delivered history preserves all decisions already issued. -/
theorem visit_prefix (table : Array Stage) (i : Nat) (xs ys : List Reply) :
    (visit table i xs).IsPrefix (visit table i (xs ++ ys)) := by
  induction xs generalizing i with
  | nil =>
    cases ys <;> simp [visit]
  | cons r rs ih =>
    cases h : table[i]?.bind (next · r) with
    | none => simp [visit, h]
    | some j => simpa [visit, h] using ih j

structure Event where
  command : Nat
  start : Nat
  finish : Nat
  deriving FromJson

structure Run where
  events : List Event
  replies : List Reply
  deriving FromJson

structure Command where
  kind : String
  deriving FromJson

def timely (now : Nat) (block : List Event) : Bool :=
  block.all fun e ↦ decide (now ≤ e.start ∧ e.start ≤ e.finish)

theorem timely_sound {now block} (h : timely now block = true) :
    ∀ e ∈ block, now ≤ e.start ∧ e.start ≤ e.finish := by
  simpa [timely] using h

def audit (table : Array Stage) (commands : Array Command) (r : Run) : Except String Nat := do
  let path := visit table 0 r.replies
  unless path.length == r.replies.length + 1 do throw "unexpected feedback"
  let mut es := r.events
  let mut sent : List Event := []
  let mut now := 0
  for (i, pos) in path.zipIdx do
    let some s := table[i]? | throw "unknown stage"
    let block := es.take s.issue.length
    unless block.map Event.command == s.issue && timely now block do throw "early or wrong command"
    unless s.issue.all (· < commands.size) do throw "unknown command"
    sent := block ++ sent
    es := es.drop s.issue.length
    match s.watch, r.replies[pos]? with
    | none, none => pure ()
    | some w, some reply =>
      let some e := sent.find? (·.command == w) | throw "observation precedes submission"
      let some c := commands[w]? | throw "unknown observer"
      unless ["factory", "m1", "m2"].contains c.kind && reply.watch == w do throw "wrong observer"
      now := max now e.finish
    | _, _ => throw "incomplete path"
  unless es.isEmpty && (sent.map Event.command).eraseDups.length == sent.length do
    throw "unused or repeated commands"
  return path.getLast!

def covered (table : Array Stage) (leaves : List Nat) : Nat → Nat → Bool
  | 0, _ => false
  | fuel+1, i =>
    match table[i]? with
    | none => false
    | some s =>
      match s.watch with
      | none => leaves.contains i
      | some _ => i < s.zero && i < s.one && s.zero != s.one &&
          covered table leaves fuel s.zero && covered table leaves fuel s.one

/-- Legal terminal executions, for any number of observations and either detector value. -/
inductive Reaches (table : Array Stage) : Nat → Nat → Prop
  | halt {i s} : table[i]? = some s → s.watch = none → Reaches table i i
  | zero {i s w leaf} : table[i]? = some s → s.watch = some w →
      Reaches table s.zero leaf → Reaches table i leaf
  | one {i s w leaf} : table[i]? = some s → s.watch = some w →
      Reaches table s.one leaf → Reaches table i leaf

/-- A property checked at the admitted leaves holds on every legal terminal execution. -/
theorem all_outcomes {table leaves fuel root leaf} {P : Nat → Prop}
    (h : covered table leaves fuel root = true) (path : Reaches table root leaf)
    (verified : ∀ l ∈ leaves, P l) : P leaf := by
  induction path generalizing fuel with
  | halt entry done =>
    cases fuel <;> simp_all [covered]
  | zero entry watch _ ih =>
    cases fuel <;> simp_all [covered, Bool.and_eq_true]
    exact ih h.1.2
  | one entry watch _ ih =>
    cases fuel <;> simp_all [covered, Bool.and_eq_true]
    exact ih h.2

def check (j : Json) : Except String Json := do
  let table ← j.getObjValAs? (Array Stage) "stages"
  let commands ← j.getObjValAs? (Array Command) "commands"
  let runs ← j.getObjValAs? (List Run) "runs"
  let leaves ← runs.mapM (audit table commands)
  unless leaves.eraseDups.length == leaves.length && covered table leaves table.size 0 do
    throw "missing or duplicate outcome path"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.Online.visit_prefix"),
    ("coverageTheorem", toJson "QCCD.Distributed.Online.all_outcomes"),
    ("timingTheorem", toJson "QCCD.Distributed.Online.timely_sound"), ("paths", toJson runs.length)]

end QCCD.Distributed.Online

