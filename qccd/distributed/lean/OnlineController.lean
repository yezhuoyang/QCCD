import OnlineCore

open Lean QCCD.Distributed.Online in
def main (args : List String) : IO UInt32 := do
  let [path] := args | IO.eprintln "expected an online controller and its executions"; return 2
  match (Json.parse (← IO.FS.readFile path)).bind check with
  | .error e => IO.eprintln e; return 1
  | .ok receipt => IO.println receipt.compress; return 0
