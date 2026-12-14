import OpticalCut

/-! Read the interaction graph through the same QCCDCert frontend as both placement proofs. -/
namespace QCCD.Distributed.OpticalSource

open Lean

def read (input : Json) : Except String Json := do
  let source ← EndpointSemantics.normalizedGates (← input.getObjValAs? String "source") true
  return Json.mkObj [("width", toJson source.stages.expanded.qubits),
    ("interactions", toJson (OpticalCut.interactions source.gates))]

end QCCD.Distributed.OpticalSource

open Lean QCCD.Distributed.OpticalSource in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_OPTICAL_SOURCE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind read)).compress
