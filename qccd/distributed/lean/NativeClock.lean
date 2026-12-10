import QCCD.Dynamic.ParallelSchedule
import Lean.Data.Json

namespace QCCD.Distributed.NativeClock

open Lean QCCD.Dynamic.Parallel

structure Node where
  key : String
  ns : Nat
  parents : List String
  locks : List String
  deriving FromJson

inductive Resource where
  | physical (name : String)
  | edge (producer consumer : String)
  deriving DecidableEq

def WellOrdered (seen : List String) : List Node → Prop
  | [] => True
  | n :: ns => n.key ∉ seen ∧ (∀ k ∈ n.parents, k ∈ seen) ∧ WellOrdered (n.key :: seen) ns

instance decOrdered (seen : List String) (nodes : List Node) : Decidable (WellOrdered seen nodes) :=
  match nodes with
  | [] => isTrue trivial
  | n :: ns => by
    let _ : Decidable (WellOrdered (n.key :: seen) ns) := decOrdered _ _
    unfold WellOrdered
    infer_instance

def event (allNodes : List Node) (n : Node) : Event Resource :=
  ⟨n.locks.map .physical ++ n.parents.map (fun p ↦ .edge p n.key) ++
    (allNodes.filter fun child ↦ child.parents.contains n.key).map (fun c ↦ .edge n.key c.key),
    n.ns, false⟩

/-- A dependency connects its two endpoints without serializing independent consumers. -/
theorem parent_conflicts {nodes : List Node} {p c : Node}
    (member : c ∈ nodes) (dep : p.key ∈ c.parents) : Conflict (event nodes p) (event nodes c) := by
  refine Or.inr (Or.inr ⟨.edge p.key c.key, ?_, ?_⟩)
  · apply List.mem_append_right
    exact List.mem_map.mpr ⟨c, List.mem_filter.mpr ⟨member, by simpa using dep⟩, rfl⟩
  · apply List.mem_append_left
    apply List.mem_append_right
    exact List.mem_map.mpr ⟨p.key, dep, rfl⟩

def compileClock (nodes : List Node) : Option (List (Event Resource × Nat)) :=
  if WellOrdered [] nodes then some (run ⟨[], 0, 0⟩ (nodes.map (event nodes))) else none

theorem clock_sound {nodes clock} (ok : compileClock nodes = some clock) :
    WellOrdered [] nodes ∧ clock.map Prod.fst = nodes.map (event nodes) ∧
    clock.Pairwise fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2 := by
  unfold compileClock at ok
  split at ok
  next h =>
    cases ok
    exact ⟨h, run_events _ _, run_exclusive _ _⟩
  next => contradiction

def replay (j : Json) : Except String Json := do
  let nodes ← j.getObjValAs? (List Node) "nodes"
  let some clock := compileClock nodes | throw "duplicate event or missing predecessor"
  return Json.mkObj [("theorem", toJson "QCCD.Distributed.NativeClock.clock_sound"),
    ("starts", toJson (clock.map Prod.snd))]

end QCCD.Distributed.NativeClock

open Lean QCCD.Distributed.NativeClock in
def main (args : List String) : IO UInt32 := do
  let [path] := args | IO.eprintln "expected a native clock witness"; return 2
  let checkFile (j : Json) : Except String Json := do
    if let .ok cases := j.getObjVal? "cases" then
      let items ← cases.getArr?
      return Json.mkObj [("cases", Json.arr (← items.mapM replay))]
    replay j
  match (Json.parse (← IO.FS.readFile path)).bind checkFile with
  | .error e => IO.eprintln e; return 1
  | .ok answer => IO.println answer.compress; return 0
