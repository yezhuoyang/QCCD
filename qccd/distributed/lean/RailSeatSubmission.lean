import NativeRailSubmission
import RailSeatCut

namespace QCCD.Distributed.RailSeatSubmission
open Lean

def verifyFile (packet : Json) : Except String Json := do
  let search ← packet.getObjValAs? Bool "minimizeRelayPairs"
  let inputs ← (← packet.getObjValAs? (List Json) "inputs").mapM fun entry ↦ do
    let .ok cut := entry.getObjVal? "cut" | return entry
    if (cut.getObjValAs? String "format").toOption != some "qccd.rail-seat-cut.v1" then return entry
    if (entry.getObjVal? "schedule").isOk then throw "cut also claims a native schedule"
    let original ← PlacedSubmission.proposal (← entry.getObjVal? "machine") search
    let (projected,_) ← RailSeatCut.project original cut
    let inner ← cut.getObjVal? "cut"
    unless (← inner.getObjValAs? String "format") == "qccd.native-seat-cut.v1" do throw "expected seat obstruction"
    return (entry.setObjVal! "machine" projected).setObjVal! "cut" inner
  NativeRailSubmission.verifyFile (packet.setObjVal! "inputs" (toJson inputs))

end QCCD.Distributed.RailSeatSubmission

open Lean QCCD.Distributed.RailSeatSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RAIL_SEAT_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
