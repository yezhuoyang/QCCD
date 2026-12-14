import OnlineReliability
import PairAdmission

/-! Bind the retry theorem to the issued commands and both successors of each policy stage. -/
namespace QCCD.Distributed.OnlineReliability
open Lean

private structure Checked where
  tree : Program
  keys : Finset String
  cover : Covers tree keys
  posted : Finset String
  parents : Finset String
  watches : Finset String
  observers : Finset Nat

private def atIndex {α} (xs : Array α) (i : Nat) : Except String α :=
  xs[i]?.elim (.error s!"unknown controller index {i}") .ok

private def decode (stages : Array Online.Stage) (commands : Array Cmd) : Except String Checked := do
  let mut done : Std.HashMap Nat Checked := ∅
  for i in (List.range stages.size).reverse do
    let stage ← atIndex stages i
    let cs ← stage.issue.mapM (atIndex commands)
    let mut posted : Finset String := ∅
    let mut parents : Finset String := ∅
    for c in cs do
      if c.key ∈ posted then throw "repeated command"
      parents := parents ∪ (c.parents.toFinset \ posted)
      posted := insert c.key posted
    unless Disjoint parents posted do throw "reservation precedes a parent"
    let localKeys := factories cs
    let node ← match stage.watch with
      | none => pure (⟨.halt cs, localKeys, .halt cs, posted, parents, ∅, ∅⟩ : Checked)
      | some w => do
        let cmd ← atIndex commands w
        unless ["factory","m1","m2"].contains cmd.kind do throw "invalid observer"
        let some l := done[stage.zero]? | throw "invalid zero successor"
        let some r := done[stage.one]? | throw "invalid one successor"
        if eq : l.keys = r.keys then
          unless Disjoint posted (l.posted ∪ r.posted) do throw "command repeated in continuation"
          let seen := l.watches ∪ r.watches
          if cmd.key ∈ seen then throw "observer repeated in continuation"
          let cover := Covers.wait cs cmd.key l.cover (eq.symm ▸ r.cover)
          returnNode cover posted parents l r w cmd.key seen stage.issue
        else throw "feedback successors request different factories"
    done := done.insert i node
  let some root := done[0]? | throw "empty controller"
  unless root.parents = ∅ && root.observers = ∅ do throw "missing command parent or observer"
  return root
where
  returnNode {tree keys} (h : Covers tree keys) (posted parents : Finset String) (l r : Checked)
      (w : Nat) (key : String) (seen : Finset String) (issued : List Nat) : Except String Checked :=
    pure ⟨tree,keys,h,posted ∪ l.posted ∪ r.posted,parents ∪ ((l.parents ∪ r.parents) \ posted),
      insert key seen,insert w (l.observers ∪ r.observers) \ issued.toFinset⟩

structure Link where
  a : Nat
  b : Nat
  goodFractions : List (Nat × Nat)
  attempts : Nat
  deriving FromJson

private def calibration (cap : Nat) (l : Link) : Except String (OpticalRetry.Calibration cap) := do
  let [(a,b),(c,d)] := l.goodFractions | throw "expected two raw-pair fractions"
  unless l.a < l.b && b > 0 && d > 0 && a ≤ b && c ≤ d && l.attempts > 0 do
    throw "invalid optical profile"
  if bound : l.attempts < cap+1 then
    return ⟨(a : ℚ)/b, (c : ℚ)/d, ⟨l.attempts,bound⟩⟩
  else throw "attempt limit exceeded"

structure Probe where
  durations : List (String × Nat)
  failed : List String
  bits : List (String × Bool)
  deriving FromJson

private def probe (root : Checked) (x : Probe) : Except String (Option Nat) := do
  let ds := x.durations.map Prod.fst
  let bs := x.bits.map Prod.fst
  unless ds.Nodup && ds.toFinset = root.keys && x.failed.toFinset ⊆ root.keys &&
      bs.Nodup && bs.toFinset ⊆ root.watches do throw "invalid timing probe"
  let durations := Std.HashMap.ofList x.durations
  let failed := x.failed.toFinset
  unless x.failed.all (fun k ↦ durations.getD k 0 > 0) do throw "zero time to exhaustion"
  let bits := Std.HashMap.ofList x.bits
  return run (durations.getD · 0) (fun k ↦ decide (k ∈ failed)) (fun k _ ↦ bits.getD k false) root.tree {}

def verify (j : Json) : Except String Json := do
  let policy ← j.getObjVal? "policy"
  let stageRecords ← policy.getObjValAs? (Array Json) "stages"
  let stages : Array Online.Stage ← stageRecords.mapM fun raw ↦ do
    let issue ← raw.getObjValAs? (List Nat) "issue"
    let watch ← raw.getObjValAs? (Option Nat) "watch"
    if watch.isNone then return ⟨issue, none, 0, 0⟩
    return ⟨issue, watch, ← raw.getObjValAs? Nat "zero", ← raw.getObjValAs? Nat "one"⟩
  let records ← policy.getObjValAs? (Array Json) "commands"
  let commands : Array Cmd ← records.mapM fun raw ↦ do
    let kind ← raw.getObjValAs? String "kind"
    let ns ← if kind = "factory" then pure 0 else raw.getObjValAs? Nat "ns"
    return ⟨← raw.getObjValAs? String "key", kind, ← raw.getObjValAs? (List String) "parents",
      ← raw.getObjValAs? (List String) "locks", ns⟩
  let root ← decode stages commands
  let source ← j.getObjVal? "run"
  let m ← source.getObjValAs? Circuit.Machine "machine"
  let jobs ← source.getObjValAs? (List Circuit.Job) "jobs"
  unless Circuit.accept m (← source.getObjValAs? (List Circuit.Gate) "sourceGates") jobs do
    throw "invalid source schedule"
  let cap ← j.getObjValAs? Nat "attemptLimit"
  let links ← j.getObjValAs? (List Link) "links"
  let mut configs : Std.HashMap (Nat × Nat) (OpticalRetry.Calibration cap) := ∅
  for l in links do
    if configs.contains (l.a,l.b) then throw "duplicate link profile"
    configs := configs.insert (l.a,l.b) (← calibration cap l)
  let mut requested : Finset String := ∅
  let mut used : Finset (Nat × Nat) := ∅
  let mut entries : Std.HashMap String (OpticalRetry.Calibration cap) := ∅
  for (job,idx) in jobs.zipIdx do
    if job.prep.isSome then
      let [q,r] := job.gate.wires | throw "invalid remote operation"
      let some a := m.homes[q]? | throw "unknown control"
      let some b := m.homes[r]? | throw "unknown target"
      let edge := (min a b,max a b)
      let some config := configs[edge]? | throw "missing link profile"
      let key := s!"pair/{idx}"
      requested := insert key requested
      used := insert edge used
      entries := entries.insert key config
  unless requested = root.keys && used.card == configs.size do throw "source requests differ from policy or links"
  let config := fun k ↦ entries.getD k ⟨0,0,0⟩
  have _mass := optical_outcome_mass root.cover config
  let probability := ∏ k ∈ root.keys, (config k).success
  let cuts ← (← j.getObjValAs? (List Probe) "probes").mapM (probe root)
  let fraction := fun (r : ℚ) ↦ toJson [toString r.num,toString r.den]
  return Json.mkObj [("completion",fraction probability),("timeout",fraction (1-probability)),
    ("requests",toJson root.keys.card),("stages",toJson stages.size),("cutNs",toJson cuts),
    ("theorem",toJson (toString ``optical_outcome_mass))]

end QCCD.Distributed.OnlineReliability

open Lean QCCD.Distributed.OnlineReliability in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RELIABILITY_INPUT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verify)).compress

