import Bridge
import NetworkBatch

/-! Compose routing equivalence with the QCCDCert execution read from each native witness. -/
namespace QCCD.Distributed.BridgeNative

open Lean NetworkCircuit

private def original (t : Bridge.Translation) (w : Json) : Except String Certificate := do
  let c ← NetworkSemantics.checkedFile w
  if h : t.lowered.stages.expanded.qubits = c.data ∧ c.data ≤ c.physical ∧
      t.lowered.gates = c.gates then
    let execution := Bridge.sourceExecution t c.execution h.1 h.2.1 h.2.2
    let report := c.report.setObjVal! "sourceRouting" (Bridge.report t)
    return ⟨c.data, c.physical, c.remote, t.original.gates, execution, report⟩
  throw "native circuit differs from the verified routed program"

private def variant (run : Json) (flags : List Bool) : Except String Json := do
  let mut bits := flags
  let mut jobs := #[]
  for j in (← run.getObjValAs? (List Json) "jobs") do
    if (← j.getObjVal? "prep") == Json.null then jobs := jobs.push j
    else
      let a :: b :: rest := bits | throw "missing feedback bits"
      jobs := jobs.push ((j.setObjVal! "m1" (toJson a)).setObjVal! "m2" (toJson b))
      bits := rest
  unless bits.isEmpty do throw "extra feedback bits"
  return run.setObjVal! "jobs" (toJson jobs)

private def batch (run : Json) (cases : List Json) : Except String Json := do
  let t ← Bridge.translation run
  let jobs ← run.getObjValAs? (List Json) "jobs"
  let r := (← jobs.filterM (fun j ↦ return (← j.getObjVal? "prep") != Json.null)).length
  unless cases.length == 4^r do throw "incomplete routed feedback enumeration"
  let flags := NetworkBatch.assignments (2*r)
  have _ := NetworkBatch.covers (seen := flags) (n := 2*r) rfl
  let mut certs := #[]
  for (w,bs) in cases.zip flags do
    unless (← w.getObjVal? "circuit") == (← variant run bs) do
      throw "feedback record changed the original source, routing, heralds or layout"
    certs := certs.push (← original t w)
  let some first := certs[0]? | throw "empty routed feedback instrument"
  let runs ← certs.toList.mapM fun c ↦ show Except String
      (NetworkCircuit.Execution first.data first.physical r t.original.gates) from do
    if h : c.data = first.data ∧ c.physical = first.physical ∧ c.remote = r ∧
        c.gates = t.original.gates then
      return by rw [← h.1, ← h.2.1, ← h.2.2.1, ← h.2.2.2]; exact c.execution
    throw "feedback record belongs to a different native instrument"
  if count : runs.length = 4^r then
    have _ := NetworkBatch.complete_channel runs count
    return Json.mkObj [("coverageTheorem",toJson "QCCD.Distributed.NetworkBatch.covers"),
      ("channelTheorem",toJson "QCCD.Distributed.NetworkBatch.complete_channel"),
      ("feedbackBits", toJson (2*r)),("cases",toJson (certs.map (·.report))),
      ("sourceRouting",Bridge.report t)]
  throw "incomplete native instrument for the original routed source"

def verifyFile (w : Json) : Except String Json := do
  if let .ok run := w.getObjVal? "sourceRun" then
    batch run (← w.getObjValAs? (List Json) "cases")
  else
    return (← original (← Bridge.translation (← w.getObjVal? "circuit")) w).report

end QCCD.Distributed.BridgeNative

open Lean QCCD.Distributed.BridgeNative in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BRIDGE_NATIVE" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
