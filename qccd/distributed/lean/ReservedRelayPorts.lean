import PairAdmission

/-! Bind the work-port choices of a lowered relay schedule to the native reservations. -/
namespace QCCD.Distributed.ReservedRelayPorts

open Lean Circuit

def allows (homes : List Nat) (rows : List (List Nat)) (j : Job) : Bool :=
  match j.prep, j.gate.wires with
  | none, _ => true
  | some p, [a,b] =>
    (homes[a]?.bind (rows[·]?)).any (·.contains p.slots.1) &&
    (homes[b]?.bind (rows[·]?)).any (·.contains p.slots.2)
  | _, _ => false

/-- Both leases of every actually scheduled Bell request belong to the work register of
the corresponding resident's module. This applies to original data and added relays. -/
theorem every_request {homes rows jobs} (checked : List.all jobs (allows homes rows) = true)
    {j : Job} (member : j ∈ jobs) {p a b} (prep : j.prep = some p) (wires : j.gate.wires = [a,b]) :
    (homes[a]?.bind (rows[·]?)).any (·.contains p.slots.1) = true ∧
    (homes[b]?.bind (rows[·]?)).any (·.contains p.slots.2) = true := by
  simpa [allows, prep, wires] using List.all_eq_true.mp checked j member

def verifyFile (run : Json) : Except String Json := do
  let raw ← run.getObjVal? "machine"
  let machine : Machine ← fromJson? raw
  let rows ← raw.getObjValAs? (List (List Nat)) "reservedWorkPorts"
  unless rows.length == machine.slots.length && (rows.zip machine.slots).all
      (fun (row,n) ↦ row.Nodup && row.all (· < n)) do throw "invalid work-port register"
  let jobs ← run.getObjValAs? (List Job) "jobs"
  let source ← run.getObjValAs? (List Circuit.Gate) "sourceGates"
  unless accept machine source jobs do throw "relay schedule fails circuit admission"
  if ok : jobs.all (allows machine.homes rows) = true then
    have _ := @every_request machine.homes rows jobs ok
    return Json.mkObj [("theorem",toJson (toString ``every_request)),
      ("scheduledPairs",toJson (jobs.countP (·.prep.isSome)))]
  throw "relay schedule consumes a Bell pair at an unreserved port"

end QCCD.Distributed.ReservedRelayPorts

open Lean QCCD.Distributed.ReservedRelayPorts in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RESERVED_RELAY_PORTS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
