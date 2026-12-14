import CodesignSubmission
import DirectPlacement

/-! Extend the ordered hardware comparison with certified direct-link placement failures. -/
namespace QCCD.Distributed.DirectSubmission

open Lean CodesignSubmission

def verifyFile (j : Json) : Except String Json := do
  let inputs ← j.getObjValAs? (List Json) "inputs"
  if inputs.isEmpty then throw "empty hardware submission"
  let source ← j.getObjValAs? String "source"
  let _ ← j.getObjValAs? Nat "bellBoundNs"
  let mut retained := #[]
  let mut direct := #[]
  for entry in inputs do
    let cut := (entry.getObjVal? "cut").toOption
    let screened := (cut.bind fun c ↦ (c.getObjValAs? String "format").toOption) == some "qccd.direct-placement-cut.v1"
    direct := direct.push screened
    if screened then
      if (entry.getObjVal? "schedule").isOk then throw "a cut cannot also claim a schedule"
      let machine ← entry.getObjVal? "machine"
      let checked ← DirectPlacement.verifyFile (Json.mkObj [("source",toJson source),("machine",machine),
        ("fixedHomes",toJson (machine.getObjVal? "homes").isOk)])
      unless (← checked.getObjValAs? String "status") == "infeasible" do throw "invalid direct placement cut"
    else
      retained := retained.push entry
  let mut remaining := []
  if !retained.isEmpty then
    let result ← CodesignSubmission.verifyFile (j.setObjVal! "inputs" (Json.arr retained))
    remaining ← result.getObjValAs? (List (Option Nat)) "costs"
  let mut costs := #[]
  for cut in direct do
    if cut then costs := costs.push none
    else
      let t :: tail := remaining | throw "missing checked hardware cost"
      costs := costs.push t
      remaining := tail
  unless remaining.isEmpty do throw "unused checked hardware costs"
  let times := costs.toList
  match h : (eligible times).argmin Prod.snd with
  | none =>
    have _ := all_cut h
    return Json.mkObj [("costs",toJson times),("selectedInput",Json.null),("worstNs",Json.null),
      ("theorem",toJson (toString ``all_cut))]
  | some p =>
    have _ := selected_minimum (show p ∈ (eligible times).argmin Prod.snd from h)
    return Json.mkObj [("costs",toJson times),("selectedInput",toJson p.1),("worstNs",toJson p.2),
      ("theorem",toJson (toString ``selected_minimum))]

end QCCD.Distributed.DirectSubmission

open Lean QCCD.Distributed.DirectSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_DIRECT_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
