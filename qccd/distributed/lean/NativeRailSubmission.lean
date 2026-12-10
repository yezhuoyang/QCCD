import NativeSeatSubmission
import NativeRailCut

namespace QCCD.Distributed.NativeRailSubmission
open Lean

def verifyFile (packet : Json) : Except String Json := do
  let search ← packet.getObjValAs? Bool "minimizeRelayPairs"
  let cases ← (← packet.getObjValAs? (List Json) "inputs").mapM fun entry ↦ do
    let .ok cut := entry.getObjVal? "cut" | return entry
    if (cut.getObjValAs? String "format").toOption != some "qccd.native-rail-cut.v1" then return entry
    if (entry.getObjVal? "schedule").isOk then throw "cut also claims a native schedule"
    let original ← PlacedSubmission.proposal (← entry.getObjVal? "machine") search
    let (projected,_) ← NativeRailCut.project original cut
    let inner ← cut.getObjVal? "cut"
    let format ← inner.getObjValAs? String "format"
    unless format == "qccd.direct-placement-cut.v1" || format == "qccd.optical-cut.v1" do
      throw "unknown optical obstruction"
    return (entry.setObjVal! "machine" projected).setObjVal! "cut" inner
  NativeSeatSubmission.verifyFile (packet.setObjVal! "inputs" (toJson cases))

end QCCD.Distributed.NativeRailSubmission

open Lean QCCD.Distributed.NativeRailSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_RAIL_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
