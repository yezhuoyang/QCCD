import ChannelProfile

/-! Check the original hardware submission before ranking native programs by optical channel. -/
namespace QCCD.Distributed.ChannelMachines

open Lean ChannelProfile NativeSequence SequenceBudget

def checkCut (source : String) (input : Json) : Except String Json := do
  let m ← input.getObjVal? "machine"
  let cut ← input.getObjVal? "cut"
  let packet := ((cut.setObjVal! "machine" m).setObjVal! "source" (toJson source)).setObjVal!
    "fixedHomes" (toJson (m.getObjVal? "homes").isOk)
  let result ← match ← cut.getObjValAs? String "format" with
    | "qccd.optical-cut.v1" => OpticalCutBinding.verifyFile packet
    | "qccd.direct-placement-cut.v1" => DirectPlacement.verifyFile packet
    | "qccd.native-seat-cut.v1" => NativeSeatCut.verifyFile packet
    | "qccd.native-rail-cut.v1" => NativeRailCut.verifyFile packet
    | "qccd.rail-seat-cut.v1" => RailSeatCut.verifyFile packet
    | _ => throw "unknown machine obstruction"
  unless (← result.getObjValAs? String "status") == "infeasible" do throw "unproved cut"
  return result

structure Group (source : String) where
  input : Json
  machine : Json
  supplied : input.getObjVal? "machine" = .ok machine
  count : Nat
  cut : Option Json
  classified : match cut with
    | none => 0 < count ∧ input.getObjValAs? Nat "controllerCount" = .ok count
    | some proof => count = 0 ∧ checkCut source input = .ok proof

def group (source : String) (input : Json) :
    Except String {g : Group source // g.input = input} := do
  match hm : input.getObjVal? "machine" with
  | .error e => throw e
  | .ok m =>
    if (input.getObjVal? "cut").isOk then
      if (input.getObjVal? "controllerCount").isOk then throw "cut also claims controllers"
      match hc : checkCut source input with
      | .error e => throw e
      | .ok c => return ⟨⟨input,m,hm,0,some c,⟨rfl,hc⟩⟩,rfl⟩
    match hn : input.getObjValAs? Nat "controllerCount" with
    | .error e => throw e
    | .ok n =>
      if h : 0 < n then return ⟨⟨input,m,hm,n,none,⟨h,hn⟩⟩,rfl⟩
      throw "each machine needs a controller or a verified cut"

def groups (source : String) : (xs : List Json) →
    Except String {gs : List (Group source) // gs.map Group.input = xs}
  | [] => pure ⟨[],rfl⟩
  | x :: xs => do
    let g ← group source x
    let rest ← groups source xs
    return ⟨g.val :: rest.val, by simp [g.property, rest.property]⟩

def owners {source} (gs : List (Group source)) : List (Group source × Nat) :=
  gs.zipIdx.flatMap fun entry ↦ List.replicate entry.1.count entry

structure Portfolio (file : Json) where
  source : String
  text : file.getObjValAs? String "source" = .ok source
  unitary : EndpointSemantics.UnitarySource
  parsed : SelectedController.parseSource file = .ok unitary
  profile : Profile
  service : file.getObjValAs? Profile "profile" = .ok profile
  inputs : List (Group source)
  covered : file.getObjValAs? (List Json) "machines" = .ok (inputs.map Group.input)
  rows : List (Row unitary profile)
  candidates : file.getObjValAs? (List Json) "candidates" = .ok (rows.map Row.input)
  aligned : rows.map (fun r ↦ some r.native.requested) =
    (owners inputs).map (fun entry ↦ (SynthesizedMachine.decode entry.1.machine).toOption)

def read (f : Json) : Except String (Portfolio f) := do
  unless (← f.getObjValAs? String "format") == "qccd.channel-machines.v1" do
    throw "unknown machine comparison format"
  match ht : f.getObjValAs? String "source", hs : SelectedController.parseSource f,
      hp : f.getObjValAs? Profile "profile", hi : f.getObjValAs? (List Json) "machines",
      hc : f.getObjValAs? (List Json) "candidates" with
  | .ok src, .ok s, .ok p, .ok xs, .ok cs =>
    if xs.isEmpty then throw "empty machine list"
    unless (p.channels.map Prod.fst).Nodup do throw "duplicate optical channel bound"
    let gs ← groups src xs
    let rs ← readRows s p cs
    unless (gs.val.map Group.count).sum == rs.val.length do throw "controller count mismatch"
    if h : rs.val.map (fun r ↦ some r.native.requested) =
        (owners gs.val).map (fun entry ↦ (SynthesizedMachine.decode entry.1.machine).toOption) then
      return ⟨src,ht,s,hs,p,hp,gs.val,hi.trans (congrArg Except.ok gs.property.symm),
        rs.val,hc.trans (congrArg Except.ok rs.property.symm),h⟩
    throw "controller inventory differs from the submitted machines"
  | _, _, _, _, _ => throw "invalid machine submission, source or service profile"

theorem selected {f} (p : Portfolio f) {r i} (pick : choose p.rows = some (r,i)) :
    ∃ g j, (owners p.inputs)[i]? = some (g,j) ∧ p.inputs[j]? = some g ∧
      (SynthesizedMachine.decode g.machine).toOption = some r.native.requested ∧
      (∀ a ∈ r.native.arms, SynthesizedMachine.Fits p.unitary.stages.expanded.qubits
        r.native.requested a) ∧
      RoutedSequence.Implements r.native.program.blocks p.unitary ∧
      replay r.table (trace r.table r.filled).val = some r.cost ∧
      ∀ t, Runtime r.table t → ∀ other ∈ p.rows, t ≤ other.cost := by
  obtain ⟨found, best⟩ := optimal pick
  have aligned := congrArg (fun xs ↦ xs[i]?) p.aligned
  simp only [List.getElem?_map, found, Option.map_some] at aligned
  cases h : (owners p.inputs)[i]? with
  | none => simp [h] at aligned
  | some pair =>
    obtain ⟨g,j⟩ := pair
    have mem := List.mem_of_getElem? h
    obtain ⟨a,ha,inGroup⟩ := List.mem_flatMap.mp mem
    obtain rfl := (List.mem_replicate.mp inGroup).2
    exact ⟨g,j,rfl,List.mem_zipIdx_iff_getElem?.mp ha,by simpa [h] using aligned.symm,
      r.native.installed,
      r.native.program.correct,(trace r.table r.filled).property,
      fun t ht other member ↦ ((exact r.filled).2 t ht).trans (best other member)⟩

theorem exhausted {f} (p : Portfolio f) (missing : choose p.rows = none) :
    ∀ g ∈ p.inputs, ∃ proof, checkCut p.source g.input = .ok proof := by
  have empty : p.rows = [] := by simpa [choose] using List.argmin_eq_none.mp missing
  have noOwners : owners p.inputs = [] := by simpa [empty] using p.aligned.symm
  intro g member
  cases h : g.cut with
  | some c =>
    have checked := g.classified
    rw [h] at checked
    exact ⟨c, checked.2⟩
  | none =>
    have checked := g.classified
    rw [h] at checked
    have pos : g.count ≠ 0 := Nat.ne_of_gt checked.1
    obtain ⟨j,hj⟩ := List.mem_iff_getElem?.mp member
    have present : (g,j) ∈ owners p.inputs := List.mem_flatMap.mpr
      ⟨(g,j),List.mem_zipIdx_iff_getElem?.mpr hj,List.mem_replicate.mpr ⟨pos,rfl⟩⟩
    simp [noOwners] at present

def Portfolio.report {f} (p : Portfolio f) : Json :=
  let win := choose p.rows
  let i := win.map Prod.snd
  let m := i.bind fun k ↦ ((owners p.inputs)[k]?).map Prod.snd
  Json.mkObj [("theorem", toJson (if win.isSome then toString ``selected else toString ``exhausted)),
    ("status", toJson (if win.isSome then "selected" else "infeasible")),
    ("selectedInput",toJson i),("selectedMachine",toJson m),("controllers",toJson (p.rows.map Row.report)),
    ("machines",toJson (p.inputs.map fun g ↦ Json.mkObj
      [("controllerCount",toJson g.count),("cut",toJson g.cut)]))]

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f receipt} (ok : verifyFile f = .ok receipt) :
    ∃ p : Portfolio f, read f = .ok p ∧ receipt = p.report := by
  cases h : read f with
  | error e => simp [verifyFile, h, Bind.bind, Except.bind] at ok
  | ok p => exact ⟨p,rfl,by
      simpa [verifyFile, h, Bind.bind, Except.bind, Pure.pure, Except.pure] using ok.symm⟩

end QCCD.Distributed.ChannelMachines

open Lean QCCD.Distributed.ChannelMachines in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CHANNEL_MACHINES" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
