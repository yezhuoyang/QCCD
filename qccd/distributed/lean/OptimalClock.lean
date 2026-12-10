import EarliestIssue
import NativeClock

namespace QCCD.Distributed.OptimalClock

open Lean NativeClock QCCD.Dynamic.Parallel

/-- This is the actual clock admitted for a distributed program. Changing independent
start times while preserving the directed conflicts cannot improve any command's start. -/
theorem admitted_earliest {ns clock} (ok : compileClock ns = some clock)
    (other : List (Event NativeClock.Resource × Nat))
    (events : other.map Prod.fst = ns.map (event ns))
    (legal : other.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2)) :
    List.Forall₂ (· ≤ ·) (clock.map Prod.snd) (other.map Prod.snd) := by
  unfold compileClock at ok
  split at ok
  · cases ok
    rw [← events]
    exact RetryClock.run_earliest other legal
  · contradiction

structure Policy where
  nodes : List Node
  starts : List Nat
  deriving FromJson

def verifyFile (j : Json) : Except String Json := do
  let policies ← j.getObjValAs? (List Policy) "policies"
  for p in policies do
    let some clock := compileClock p.nodes | throw "invalid issue order"
    unless clock.map Prod.snd == p.starts do throw "recorded starts differ from the earliest clock"
  return Json.mkObj [("theorem",toJson "QCCD.Distributed.OptimalClock.admitted_earliest"),
    ("policies",toJson policies.length)]

end QCCD.Distributed.OptimalClock

open Lean QCCD.Distributed.OptimalClock in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPTIMAL_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println result.compress
    | .error message => throw (IO.userError message)
