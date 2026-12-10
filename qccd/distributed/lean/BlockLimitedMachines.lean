import ChannelMachines
import LocalBlockBudget

/-! Rank native controllers while distinguishing a signed-arm budget cut from a hardware cut. -/
namespace QCCD.Distributed.BlockLimitedMachines

open Lean ChannelProfile SequenceBudget

def budgetPacket (src : String) (limit : Nat) (entry : Json) : Except String Json := do
  let evidence ← entry.getObjVal? "blockCut"
  let mut packet := Json.mkObj [("format","qccd.local-block-budget.v1"),("source",toJson src),
    ("machine",← entry.getObjVal? "machine"),("blockLimit",toJson limit)]
  for (key,value) in (← evidence.getObj?).toList do
    unless key == "groups" || key == "divisor" do throw "unexpected signed budget witness field"
    packet := packet.setObjVal! key value
  return packet

def budgetCut (src : String) (limit : Nat) (entry : Json) : Except String Json := do
  if (entry.getObjVal? "cut").isOk || (entry.getObjVal? "controllerCount").isOk then
    throw "budget exclusion also claims a physical obstruction or native program"
  let report ← LocalBlockBudget.verifyFile (← budgetPacket src limit entry)
  unless (← report.getObjValAs? String "status") == "requires-remote" do throw "missing budget cut"
  return report

inductive Entry (src : String) (limit : Nat)
  | physical (g : ChannelMachines.Group src)
  | limited (raw proof : Json) (checked : budgetCut src limit raw = .ok proof)

namespace Entry
def raw {s n} : Entry s n → Json
  | .physical g => g.input
  | .limited input .. => input

def count {s n} : Entry s n → Nat
  | .physical g => g.count
  | .limited .. => 0

def machine {s n} (g : Entry s n) := (g.raw.getObjVal? "machine").toOption.getD Json.null

def report {s n} (g : Entry s n) : Json := match g with
  | .physical p => Json.mkObj [("controllerCount",toJson p.count),("cut",toJson p.cut)]
  | .limited _ proof _ => Json.mkObj [("controllerCount",toJson 0),("blockCut",proof)]
end Entry

def entry (s : String) (n : Nat) (x : Json) :
    Except String {g : Entry s n // g.raw = x} := do
  if (x.getObjVal? "blockCut").isOk then
    match h : budgetCut s n x with
    | .ok c => return ⟨.limited x c h,rfl⟩
    | .error e => throw e
  let p ← ChannelMachines.group s x
  return ⟨.physical p.val,p.property⟩

def entries (s : String) (n : Nat) : (xs : List Json) →
    Except String {gs : List (Entry s n) // gs.map Entry.raw = xs}
  | [] => pure ⟨[],rfl⟩
  | x :: xs => do
    let g ← entry s n x
    let tail ← entries s n xs
    return ⟨g.val :: tail.val,by simp [g.property, tail.property]⟩

def owners {s n} (gs : List (Entry s n)) :=
  gs.zipIdx.flatMap fun e ↦ List.replicate e.1.count e

def family (f : Json) (ms : List Json) : Except String (Option Json) := do
  if (f.getObjVal? "template").isOk || (f.getObjVal? "budget").isOk then
    return some (← FactoryBudget.verifyFile (f.setObjVal! "machines" (toJson ms)))
  if ms.isEmpty then throw "empty machine submission"
  return none

structure Portfolio (f : Json) where
  source : String
  text : f.getObjValAs? String "source" = .ok source
  unitary : EndpointSemantics.UnitarySource
  parsed : SelectedController.parseSource f = .ok unitary
  limit : Nat
  budget : f.getObjValAs? Nat "blockLimit" = .ok limit
  profile : Profile
  service : f.getObjValAs? Profile "profile" = .ok profile
  inputs : List (Entry source limit)
  covered : f.getObjValAs? (List Json) "machines" = .ok (inputs.map Entry.raw)
  wiring : Option Json
  complete : family f (inputs.map Entry.machine) = .ok wiring
  rows : List (Row unitary profile)
  candidates : f.getObjValAs? (List Json) "candidates" = .ok (rows.map Row.input)
  small : ∀ r ∈ rows, ∀ block ∈ r.table, block.length ≤ limit
  aligned : rows.map (fun r ↦ some r.native.requested) =
    (owners inputs).map (fun e ↦ (SynthesizedMachine.decode e.1.machine).toOption)

def read (f : Json) : Except String (Portfolio f) := do
  unless (← f.getObjValAs? String "format") == "qccd.block-limited-machines.v1" do throw "unknown format"
  match ht : f.getObjValAs? String "source", hp : SelectedController.parseSource f,
      hn : f.getObjValAs? Nat "blockLimit", hb : f.getObjValAs? Profile "profile",
      hi : f.getObjValAs? (List Json) "machines", hc : f.getObjValAs? (List Json) "candidates" with
  | .ok src,.ok parsed,.ok n,.ok profile,.ok ms,.ok cs =>
    unless 0 < n && n < 8 && (profile.channels.map Prod.fst).Nodup do throw "invalid arm or service budget"
    let gs ← entries src n ms
    let rs ← readRows parsed profile cs
    for c in cs do
      let banks ← (← c.getObjVal? "program").getObjValAs? (List (List Json)) "banks"
      unless banks.all (fun b ↦ b.length ≤ n) do throw "installed bank exceeds the arm budget"
    if small : ∀ r ∈ rs.val, ∀ block ∈ r.table, block.length ≤ n then
      if aligned : rs.val.map (fun r ↦ some r.native.requested) =
          (owners gs.val).map (fun e ↦ (SynthesizedMachine.decode e.1.machine).toOption) then
        match hw : family f (gs.val.map Entry.machine) with
        | .error e => throw e
        | .ok w => return ⟨src,ht,parsed,hp,n,hn,profile,hb,gs.val,
            hi.trans (congrArg Except.ok gs.property.symm),w,hw,rs.val,
            hc.trans (congrArg Except.ok rs.property.symm),small,aligned⟩
    throw "the signed controllers differ from the hardware or block budget"
  | _,_,_,_,_,_ => throw "invalid signed-budget submission"

theorem selected {f} (p : Portfolio f) {r i} (pick : choose p.rows = some (r,i)) :
    ∃ g j, (owners p.inputs)[i]? = some (g,j) ∧ p.inputs[j]? = some g ∧
      (SynthesizedMachine.decode g.machine).toOption = some r.native.requested ∧
      (∀ block ∈ r.table, block.length ≤ p.limit) ∧
      RoutedSequence.Implements r.native.program.blocks p.unitary ∧
      ∀ t, Runtime r.table t → ∀ other ∈ p.rows, t ≤ other.cost := by
  obtain ⟨found,best⟩ := optimal pick
  have aligned := congrArg (fun xs ↦ xs[i]?) p.aligned
  simp only [List.getElem?_map,found,Option.map_some] at aligned
  cases ho : (owners p.inputs)[i]? with
  | none => simp [ho] at aligned
  | some pair =>
    obtain ⟨g,j⟩ := pair
    obtain ⟨a,ha,inGroup⟩ := List.mem_flatMap.mp (List.mem_of_getElem? ho)
    obtain rfl := (List.mem_replicate.mp inGroup).2
    exact ⟨g,j,rfl,List.mem_zipIdx_iff_getElem?.mp ha,by simpa [ho] using aligned.symm,
      p.small r (List.mem_of_getElem? found),r.native.program.correct,
      fun t ht other member ↦ ((exact r.filled).2 t ht).trans (best other member)⟩

theorem exhausted {f} (p : Portfolio f) (missing : choose p.rows = none) :
    ∀ g ∈ p.inputs, (∃ proof, budgetCut p.source p.limit g.raw = .ok proof) ∨
      (∃ proof, ChannelMachines.checkCut p.source g.raw = .ok proof) := by
  have empty : p.rows = [] := by simpa [choose] using List.argmin_eq_none.mp missing
  have noOwners : owners p.inputs = [] := by simpa [empty] using p.aligned.symm
  intro g member
  cases g with
  | limited x proof checked => exact .inl ⟨proof,checked⟩
  | physical g =>
    have checked := g.classified
    cases h : g.cut with
    | some c => rw [h] at checked; exact .inr ⟨c,checked.2⟩
    | none =>
      rw [h] at checked
      obtain ⟨j,hj⟩ := List.mem_iff_getElem?.mp member
      have present : (Entry.physical g,j) ∈ owners p.inputs := List.mem_flatMap.mpr
        ⟨(_,j),List.mem_zipIdx_iff_getElem?.mpr hj,List.mem_replicate.mpr ⟨Nat.ne_of_gt checked.1,rfl⟩⟩
      simp [noOwners] at present

def Portfolio.report {f} (p : Portfolio f) : Json := Id.run do
  let win := choose p.rows
  let i := win.map Prod.snd
  let owner := i.bind fun k ↦ (owners p.inputs)[k]?
  let anyCut := p.inputs.any fun g ↦ (g.raw.getObjVal? "blockCut").isOk
  let status := if win.isSome then "selected" else if p.inputs.isEmpty then "infeasible-budget"
    else if anyCut then "no-controller-within-block-limit" else "infeasible"
  let mut result := Json.mkObj [("status",toJson status),("blockLimit",toJson p.limit),
    ("selectedInput",toJson i),("selectedMachine",toJson (owner.map Prod.snd)),
    ("machines",toJson (p.inputs.map Entry.report)),("controllers",toJson (p.rows.map Row.report)),
    ("theorem",toJson (if win.isSome then toString ``selected else toString ``exhausted))]
  if let some proof := p.wiring then
    result := result.setObjVal! "wiringProof" proof
    result := result.setObjVal! "budget" ((proof.getObjVal? "budget").toOption.getD Json.null)
    result := result.setObjVal! "wirings" (toJson p.inputs.length)
    let lanes := owner.bind fun (g,_) ↦ (g.machine.getObjVal? "factoryLanes").toOption
    result := result.setObjVal! "selectedFactoryLanes" (toJson lanes)
  return result

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f receipt} (ok : verifyFile f = .ok receipt) :
    ∃ p : Portfolio f, read f = .ok p ∧ receipt = p.report := by
  cases h : read f with
  | error e => simp [verifyFile,h,Bind.bind,Except.bind] at ok
  | ok p => exact ⟨p,rfl,by
      simpa [verifyFile,h,Bind.bind,Except.bind,Pure.pure,Except.pure] using ok.symm⟩

end QCCD.Distributed.BlockLimitedMachines

open Lean QCCD.Distributed.BlockLimitedMachines in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_BLOCK_LIMITED_MACHINES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
