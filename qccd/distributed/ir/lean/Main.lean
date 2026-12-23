import Check
/-! `lean --run Main.lean case.txt ...`: one line per case, `accept` or `refuse` and why. -/
open QCCD.Distributed.IR in
def main (args : List String) : IO UInt32 := do
  let mut bad := false
  for path in args do
    match read (← IO.FS.readFile path) with
    | .error e => IO.println s!"{path}\terror\t{e}"; bad := true
    | .ok c =>
      let ps := parts c
      let ok := ps.all Prod.snd
      let failed := ps.filterMap fun (n, b) => if b then none else some n
      IO.println s!"{path}\t{if ok then "accept" else "refuse"}\t{"; ".intercalate failed}"
      unless ok do bad := true
  return if bad then 1 else 0
