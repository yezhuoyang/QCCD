import NativeRelayCost

namespace QCCD.Distributed.OrderedRelayCost

open Lean Circuit NativeRelayCost

/-- Relabeling issued addresses recovers the original relay requests in every signed history. -/
theorem original_requests {jobs : List Job} {bs : List Bank} {address : Nat → Nat}
    (mapped : ((requests 0 (bs.flatMap Bank.ops)).map address).Perm (requests 0 (shape jobs)))
    {actual} (execution : Issues 0 bs actual) :
    (actual.map address).Perm (requests 0 (shape jobs)) ∧
      actual.length = jobs.countP (fun j ↦ j.prep.isSome) := by
  have aligned := ((issued_jobs execution).map address).trans mapped
  exact ⟨aligned, by simpa using aligned.length_eq.trans (count_requests jobs 0)⟩

open private readBank from NativeRelayCost in
def verifyFile (packet : Json) : Except String Json := do
  let bound ← RelayPlacementCost.verifyFile packet
  let run ← packet.getObjVal? "run"
  unless (← packet.getObjVal? "source") == (← (← run.getObjVal? "routing").getObjVal? "source") do
    throw "different original relay circuit"
  let design ← SynthesizedMachine.decode (← run.getObjVal? "machine")
  let banks ← (← packet.getObjValAs? (List (List Json)) "banks").mapM
    (readBank design (design.homes.getD []).length)
  let order ← packet.getObjValAs? (List Nat) "order"
  let bs ← order.mapM fun i ↦ banks[i]?.elim (throw "absent native relay block") pure
  let jobs ← run.getObjValAs? (List Job) "jobs"
  let source := shape jobs
  let ids ← packet.getObjValAs? (List Nat) "relayJobOrder"
  unless ids.Perm (List.range jobs.length) do throw "relay job addresses are not a permutation"
  let mapped ← ids.mapM fun i ↦ source[i]?.elim (throw "absent original relay job") pure
  unless mapped == bs.flatMap Bank.ops do throw "issued native jobs differ from their relay addresses"
  let address := fun (i : Nat) ↦ ids[i]?.getD jobs.length
  let issued := requests 0 (bs.flatMap Bank.ops)
  let original := requests 0 source
  if matched : (issued.map address).Perm original then
    have _ := fun actual ↦ @original_requests jobs bs address matched actual
    unless original.length == (← bound.getObjValAs? Nat "scheduledPairs") do
      throw "different Bell demand"
    return (bound.setObjVal! "nativeTheorem" (toJson (toString ``original_requests)))
      |>.setObjVal! "nativeRequestJobs" (toJson issued)
      |>.setObjVal! "originalRequestJobs" (toJson original)
      |>.setObjVal! "relayJobOrder" (toJson ids)
      |>.setObjVal! "checkedNativeArms" (toJson (banks.map (·.arms.length)).sum)
  throw "issued Bell requests differ from the original relay preparations"

end QCCD.Distributed.OrderedRelayCost

open Lean QCCD.Distributed.OrderedRelayCost in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_ORDERED_RELAY_COST" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
