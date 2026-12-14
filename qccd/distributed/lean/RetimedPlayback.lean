import RetimedChannel

namespace QCCD.Distributed.RetimedPlayback
open Lean

def verifyFile (j : Json) : Except String Json := do
  let cases ← j.getObjValAs? (List Json) "cases"
  let runs ← cases.mapM fun row ↦ do
    RetimedChannel.playClocks (← row.getObjVal? "arm") (← row.getObjValAs? (List (List Nat)) "profiles")
  return Json.mkObj [("theorem",toJson (toString ``RetimedInstrument.all_durations)),("runs",toJson runs)]

end QCCD.Distributed.RetimedPlayback

open Lean QCCD.Distributed.RetimedPlayback in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RETIMED_PLAYBACK" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
