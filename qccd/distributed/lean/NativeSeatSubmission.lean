import NativeSeatCut
import PlacedSubmission

/-! Rank the original hardware proposals, including certified native entry-space failures. -/
namespace QCCD.Distributed.NativeSeatSubmission

open Lean CodesignSubmission PlacedSubmission

def verifyFile (packet : Json) : Except String Json := do
  let inputs ← packet.getObjValAs? (List Json) "inputs"
  if inputs.isEmpty then throw "empty hardware submission"
  let source ← packet.getObjVal? "source"
  let _ ← packet.getObjValAs? Nat "bellBoundNs"
  let search ← packet.getObjValAs? Bool "minimizeRelayPairs"
  let mut times : Array (Option Nat) := #[]
  let mut homes := #[]
  let mut pairs : Array (Option Nat) := #[]
  let mut priced : Array Cost := #[]
  for (entry,i) in inputs.zipIdx do
    let cut := (entry.getObjVal? "cut").toOption
    if (cut.bind fun x ↦ (x.getObjValAs? String "format").toOption) == some "qccd.native-seat-cut.v1" then
      if (entry.getObjVal? "schedule").isOk then throw "cut also claims a native schedule"
      let design ← proposal (← entry.getObjVal? "machine") search
      let check ← NativeSeatCut.verifyFile (((cut.getD Json.null).setObjVal! "machine" design)
        |>.setObjVal! "source" source)
      unless (← check.getObjValAs? String "status") == "infeasible" do throw "unproved native seat cut"
      times := times.push none
      homes := homes.push Json.null
      pairs := pairs.push none
    else
      let result ← PlacedSubmission.verifyFile (packet.setObjVal! "inputs" (.arr #[entry]))
      let [t] ← result.getObjValAs? (List (Option Nat)) "costs" | throw "missing native cost"
      let [h] ← result.getObjValAs? (List Json) "installedDataHomes" | throw "missing placement"
      let [n] ← result.getObjValAs? (List (Option Nat)) "bellPairs" | throw "missing Bell count"
      if let some time := t then
        let some demand := n | throw "missing installed factory demand"
        priced := priced.push ⟨i,demand,time⟩
      times := times.push t
      homes := homes.push h
      pairs := pairs.push n
  let report := Json.mkObj [("costs",toJson times),("installedDataHomes",.arr homes),
    ("bellPairs",toJson pairs),("paretoInputs",toJson ((frontier priced.toList).map Cost.input)),
    ("frontierTheorem",toJson (toString ``frontier_exact))]
  match h : (eligible times.toList).argmin Prod.snd with
  | none =>
    have _ := all_cut h
    return report.setObjVal! "selectedInput" Json.null |>.setObjVal! "worstNs" Json.null
      |>.setObjVal! "theorem" (toJson (toString ``all_cut))
  | some p =>
    have _ := selected_minimum (show p ∈ (eligible times.toList).argmin Prod.snd from h)
    return report.setObjVal! "selectedInput" (toJson p.1) |>.setObjVal! "worstNs" (toJson p.2)
      |>.setObjVal! "theorem" (toJson (toString ``selected_minimum))

end QCCD.Distributed.NativeSeatSubmission

open Lean QCCD.Distributed.NativeSeatSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_SEAT_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
