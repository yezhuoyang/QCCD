import NativeColumns

open Lean QCCD.Distributed.NativeBranch in
def main (args : List String) : IO UInt32 := do
  let [path] := args | IO.eprintln "expected a native branch"; return 2
  let checkFile (j : Json) : Except String Json := do
    if let .ok cases := j.getObjVal? "cases" then
      let items ← cases.getArr?
      return Json.mkObj [("cases", Json.arr (← items.mapM run))]
    run j
  match (Json.parse (← IO.FS.readFile path)).bind checkFile with
  | .error e => IO.eprintln e; return 1
  | .ok answer => IO.println answer.compress; return 0
