import EndpointSemantics

namespace QCCD.Distributed.SourceLowering

open Lean EndpointSemantics

/-- Check the complete source expansion before synthesizing any endpoint controller. -/
def verifyFile (input : Json) : Except String Json := do
  let original ← normalizedGates (← input.getObjValAs? String "source") true
  let expanded ← normalizedGates (← input.getObjValAs? String "expanded")
  if same : original.signature = expanded.signature then
    have _ := scheduled_source same
    return Json.mkObj [("theorem", toJson (toString ``EndpointSemantics.scheduled_source)),
      ("qubits", toJson original.stages.expanded.qubits), ("gates", toJson original.gates.length)]
  throw "scheduled expansion differs from the parsed input circuit"

end QCCD.Distributed.SourceLowering

open Lean QCCD.Distributed.SourceLowering in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_SOURCE_LOWERING" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
