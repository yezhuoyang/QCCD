import Lean

namespace QCCD.Distributed.FactoryResources

/-- Each output slot names the preparation lane that feeds it. Lane names are local to a module. -/
abbrev Lanes := Option (List (List Nat))

def valid (lanes : Lanes) (slots : List Nat) : Bool :=
  lanes.all (fun rows ↦ rows.map List.length == slots)

def lane (lanes : Lanes) (owner slot : Nat) : Nat :=
  ((lanes.bind (·[owner]?)).bind (·[slot]?)).getD 0

def lock (lanes : Lanes) (owner slot : Nat) : String :=
  match lane lanes owner slot with
  | 0 => s!"factory/{owner}"
  | k => s!"factory/{owner}/{k}"

end QCCD.Distributed.FactoryResources
