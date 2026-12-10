import NativeRelayCost
import RelayDemand
import ReservedRelayPorts

namespace QCCD.Distributed.PlannedRelayNative

open Lean Circuit NativeRelayCost

/-- At any completed signed execution, translating issue addresses back into plan order
recovers precisely the Bell requests predicted before the first herald. -/
theorem issue_plan {m gates bs} {address : Nat → Nat}
    (aligned : ((requests 0 (bs.flatMap Bank.ops)).map address).Perm
      (requests 0 (RelayDemand.stream m gates))) {actual} (issued : Issues 0 bs actual) :
    (actual.map address).Perm (requests 0 (RelayDemand.stream m gates)) := by
  exact ((issued_jobs issued).map address).trans aligned

open private readBank from NativeRelayCost in
def verifyFile (packet : Json) : Except String Json := do
  let report ← RelayDemand.verifyFile packet
  let plan ← packet.getObjVal? "plan"
  let hardware ← plan.getObjVal? "machine"
  let m ← fromJson? (α := Machine) hardware
  let design ← SynthesizedMachine.decode hardware
  let gates ← plan.getObjValAs? (List Circuit.Gate) "sourceGates"
  let source := RelayDemand.stream m gates
  let raw ← packet.getObjValAs? (List (List Json)) "banks"
  let lib ← raw.mapM (readBank design m.homes.length)
  let order ← packet.getObjValAs? (List Nat) "order"
  let bs ← order.mapM fun i ↦ lib[i]?.elim (throw "absent native relay block") pure
  let ids ← packet.getObjValAs? (List Nat) "relayJobOrder"
  unless ids.Perm (List.range source.length) do throw "incomplete planned relay addresses"
  let mapped ← ids.mapM fun i ↦ source[i]?.elim (throw "absent planned gate") pure
  unless mapped == bs.flatMap Bank.ops do throw "native gate or preparation differs from plan"
  let address := fun i ↦ ids[i]?.getD source.length
  let issued := requests 0 (bs.flatMap Bank.ops)
  let original := requests 0 source
  if aligned : (issued.map address).Perm original then
    have _ := fun actual ↦ @issue_plan m gates bs address aligned actual
    unless original.length == (← report.getObjValAs? Nat "plannedPairs") do
      throw "physical and planned counts differ"
    let mut result := report
    if (← hardware.getObj?).contains "reservedWorkPorts" then
      let rows ← hardware.getObjValAs? (List (List Nat)) "reservedWorkPorts"
      unless rows.length == m.slots.length && (rows.zip m.slots).all
          (fun (row,n) ↦ row.Nodup && row.all (· < n)) do throw "invalid reserved relay ports"
      for arm in raw.flatten do
        let jobs ← (← arm.getObjVal? "circuit").getObjValAs? (List Job) "jobs"
        if kept : jobs.all (ReservedRelayPorts.allows m.homes rows) = true then
          have _ := @ReservedRelayPorts.every_request m.homes rows jobs kept
          pure ()
        else throw "signed native arm uses an unreserved planned relay port"
      result := result.setObjVal! "reservedRelayPorts" (Json.mkObj [
        ("theorem", toJson (toString ``ReservedRelayPorts.every_request)),
        ("scheduledPairs", toJson issued.length)])
    return (result.setObjVal! "nativeTheorem" (toJson (toString ``issue_plan)))
      |>.setObjVal! "scheduledPairs" (toJson issued.length)
      |>.setObjVal! "nativeRequestJobs" (toJson issued)
      |>.setObjVal! "originalRequestJobs" (toJson original)
      |>.setObjVal! "relayJobOrder" (toJson ids)
      |>.setObjVal! "checkedNativeArms" (toJson raw.flatten.length)
  throw "native requests differ from the pre-herald addresses"

end QCCD.Distributed.PlannedRelayNative

open Lean QCCD.Distributed.PlannedRelayNative in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_PLANNED_RELAY_NATIVE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
