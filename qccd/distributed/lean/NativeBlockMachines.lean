import BlockLimitedMachines
import NativeBlockBudget

/-! Compare controllers on original hardware with additional resident-space exclusions. -/
namespace QCCD.Distributed.NativeBlockMachines

open Lean BlockLimitedMachines ChannelProfile SequenceBudget

abbrev machine (g : Json) := (g.getObjVal? "machine").toOption.getD Json.null

def project (source : String) (limit : Nat) (g : Json) : Except String (Json × Option Json) := do
  let fields ← g.getObj?
  if !fields.contains "nativeBlockCut" then return (g,none)
  if ["controllerCount","cut","blockCut"].any fields.contains then throw "conflicting native seat exclusion"
  let evidence ← g.getObjVal? "nativeBlockCut"
  let fields ← evidence.getObj?
  unless fields.size == 2 do throw "unexpected native seat witness fields"
  let groups ← evidence.getObjValAs? (List (List Nat)) "groups"
  let divisor ← evidence.getObjValAs? Nat "divisor"
  let proof ← NativeBlockBudget.verifyFile (Json.mkObj [
    ("format","qccd.native-block-budget.v1"),("source",toJson source),("blockLimit",toJson limit),
    ("machine",machine g),("groups",toJson groups),("divisor",toJson divisor)])
  let m := (machine g).setObjVal! "capacity" (← proof.getObjVal? "residentCapacity")
  return (Json.mkObj [("machine",m),("blockCut",evidence)],some proof)

def originalAt (ms : List Json) (i : Nat) :=
  ms[i]?.bind fun g ↦ (SynthesizedMachine.decode (machine g)).toOption

def coreFile (f : Json) (ps : List (Json × Option Json)) := Json.mkObj [
  ("format","qccd.block-limited-machines.v1"),("machines",toJson (ps.map Prod.fst)),
  ("source",f.getObjValD "source"),("blockLimit",f.getObjValD "blockLimit"),
  ("profile",f.getObjValD "profile"),("candidates",f.getObjValD "candidates")]

structure Checked (f : Json) where
  originals : List Json
  submitted : f.getObjValAs? (List Json) "machines" = .ok originals
  source : String
  text : f.getObjValAs? String "source" = .ok source
  limit : Nat
  budget : f.getObjValAs? Nat "blockLimit" = .ok limit
  projections : List (Json × Option Json)
  bound : originals.mapM (project source limit) = .ok projections
  wiring : Option Json
  familyBound : family f (originals.map machine) = .ok wiring
  core : Portfolio (coreFile f projections)
  sameBudget : core.limit = limit
  sameSource : f.getObjValAs? String "source" = .ok core.source
  sameCandidates : f.getObjValAs? (List Json) "candidates" = .ok (core.rows.map Row.input)
  sameProfile : f.getObjValAs? Profile "profile" = .ok core.profile
  sameProgram : SelectedController.parseSource f = .ok core.unitary
  aligned : core.rows.map (fun r ↦ some r.native.requested) =
    (owners core.inputs).map (fun e ↦ originalAt originals e.2)

def read (f : Json) : Except String (Checked f) := do
  unless (← f.getObjValAs? String "format") == "qccd.native-block-machines.v1" do throw "unknown native budget format"
  match hm : f.getObjValAs? (List Json) "machines", hs : f.getObjValAs? String "source",
      hn : f.getObjValAs? Nat "blockLimit" with
  | .ok ms,.ok src,.ok n =>
    match hp : ms.mapM (project src n), hw : family f (ms.map machine) with
    | .ok ps,.ok wiring =>
      unless ps.any (·.2.isSome) do throw "missing native resident-space exclusion"
      let p ← BlockLimitedMachines.read (coreFile f ps)
      if aligned : p.rows.map (fun r ↦ some r.native.requested) =
          (owners p.inputs).map (fun e ↦ originalAt ms e.2) then
        have bound : p.limit = n := Except.ok.inj (p.budget.symm.trans hn)
        return ⟨ms,hm,src,hs,n,hn,ps,hp,wiring,hw,p,bound,p.text,p.candidates,p.service,
          p.parsed,aligned⟩
      throw "original machines, source or service profile differ from the native comparison"
    | .error e,_ | _,.error e => throw e
  | _,_,_ => throw "invalid native block machine submission"

theorem selected {f} (p : Checked f) {r i} (pick : choose p.core.rows = some (r,i)) :
    ∃ g j, (owners p.core.inputs)[i]? = some (g,j) ∧
      originalAt p.originals j = some r.native.requested ∧
      (∀ block ∈ r.table, block.length ≤ p.limit) ∧
      RoutedSequence.Implements r.native.program.blocks p.core.unitary ∧
      ∀ t, Runtime r.table t → ∀ other ∈ p.core.rows, t ≤ other.cost := by
  obtain ⟨g,j,owner,_,_,fits,implements,best⟩ := BlockLimitedMachines.selected p.core pick
  have aligned := congrArg (fun xs ↦ xs[i]?) p.aligned
  simp only [List.getElem?_map,(optimal pick).1,owner,Option.map_some] at aligned
  exact ⟨g,j,owner,by simpa using aligned.symm,p.sameBudget ▸ fits,implements,best⟩

theorem exhausted {f} (p : Checked f) (missing : choose p.core.rows = none) :
    p.originals.mapM (project p.source p.limit) = .ok p.projections ∧
    ∀ g ∈ p.core.inputs, (∃ proof, budgetCut p.core.source p.core.limit g.raw = .ok proof) ∨
      (∃ proof, ChannelMachines.checkCut p.core.source g.raw = .ok proof) :=
  ⟨p.bound,BlockLimitedMachines.exhausted p.core missing⟩

def Checked.report {f} (p : Checked f) : Json := Id.run do
  let win := choose p.core.rows
  let rows := (p.core.inputs.zip p.projections).map fun (g,_,proof) ↦
    match proof with
    | some c => Json.mkObj [("controllerCount",toJson 0),("blockCut",c)]
    | none => g.report
  let mut r := (p.core.report.setObjVal! "machines" (toJson rows)).setObjVal! "theorem"
    (toJson (if win.isSome then toString ``selected else toString ``exhausted))
  if let some w := p.wiring then
    r := r.setObjVal! "wiringProof" w |>.setObjVal! "budget" ((w.getObjVal? "budget").toOption.getD Json.null)
      |>.setObjVal! "wirings" (toJson p.originals.length)
    let lanes := win.bind fun (_,i) ↦ (owners p.core.inputs)[i]?.bind fun (_,j) ↦
      p.originals[j]?.bind fun g ↦ ((machine g).getObjVal? "factoryLanes").toOption
    r := r.setObjVal! "selectedFactoryLanes" (toJson lanes)
  return r

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f r} (ok : verifyFile f = .ok r) :
    ∃ p : Checked f, read f = .ok p ∧ r = p.report := by
  cases h : read f with
  | error e => simp [verifyFile,h,Bind.bind,Except.bind] at ok
  | ok p => exact ⟨p,rfl,by
      simpa [verifyFile,h,Bind.bind,Except.bind,Pure.pure,Except.pure] using ok.symm⟩

end QCCD.Distributed.NativeBlockMachines

open Lean QCCD.Distributed.NativeBlockMachines in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_NATIVE_BLOCK_MACHINES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
