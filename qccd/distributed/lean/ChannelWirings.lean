import ChannelMachines

/-! Check all ways of wiring a template's output ports using an exact Bell lane budget. -/
namespace QCCD.Distributed.ChannelWirings

open Lean ChannelProfile ChannelMachines FactoryBudget SequenceBudget

def machineFile (f : Json) := f.setObjVal! "format" (toJson "qccd.channel-machines.v1")

/-- An empty hardware family still has an original circuit and a service contract. -/
def readMachines (f : Json) : Except String (Portfolio f) := do
  match hi : f.getObjValAs? (List Json) "machines" with
  | .ok [] =>
    match ht : f.getObjValAs? String "source", hs : SelectedController.parseSource f,
        hp : f.getObjValAs? Profile "profile", hc : f.getObjValAs? (List Json) "candidates" with
    | .ok src, .ok s, .ok p, .ok [] =>
      unless (p.channels.map Prod.fst).Nodup do throw "duplicate optical channel bound"
      return ⟨src,ht,s,hs,p,hp,[],hi,[],hc,rfl⟩
    | _, _, _, _ => throw "empty hardware family requires valid inputs and no controllers"
  | _ => ChannelMachines.read f

abbrev Wiring := List (List Nat)

def lanes {source} (g : ChannelMachines.Group source) :=
  (g.machine.getObjValAs? Wiring "factoryLanes").toOption

structure Family (f : Json) where
  template : Json
  original : f.getObjVal? "template" = .ok template
  slots : List Nat
  ports : template.getObjValAs? (List Nat) "slots" = .ok slots
  budget : Nat
  requested : f.getObjValAs? Nat "budget" = .ok budget
  portfolio : Portfolio (machineFile f)
  hardware : (portfolio.inputs.map (fun g ↦ g.machine) ==
    (wirings slots budget).map (fun w ↦ template.setObjVal! "factoryLanes" (toJson w))) = true
  aligned : portfolio.inputs.map lanes = (wirings slots budget).map some

def read (f : Json) : Except String (Family f) := do
  unless (← f.getObjValAs? String "format") == "qccd.channel-wirings.v1" do throw "unknown wiring format"
  match ht : f.getObjVal? "template", hb : f.getObjValAs? Nat "budget" with
  | .ok template, .ok budget =>
    match hs : template.getObjValAs? (List Nat) "slots" with
    | .ok slots =>
      let p ← readMachines (machineFile f)
      let ws := wirings slots budget
      if hw : (p.inputs.map (fun g ↦ g.machine) ==
          ws.map (fun w ↦ template.setObjVal! "factoryLanes" (toJson w))) = true then
        if ha : p.inputs.map lanes = ws.map some then return ⟨template,ht,slots,hs,budget,hb,p,hw,ha⟩
      throw "hardware submission differs from the complete factory wiring family"
    | .error e => throw e
  | _, _ => throw "missing hardware template or lane budget"

theorem covers {f} (h : Family f) {w} (fit : Fits h.slots h.budget w) :
    ∃ g ∈ h.portfolio.inputs, lanes g = some w := by
  have m := List.mem_map_of_mem (f := some) (complete fit)
  rw [← h.aligned] at m
  exact List.mem_map.mp m

theorem selected {f} (h : Family f) {r i} (pick : choose h.portfolio.rows = some (r,i)) :
    ∃ g j w, (owners h.portfolio.inputs)[i]? = some (g,j) ∧ h.portfolio.inputs[j]? = some g ∧
      lanes g = some w ∧ Fits h.slots h.budget w ∧
      (SynthesizedMachine.decode g.machine).toOption = some r.native.requested ∧
      RoutedSequence.Implements r.native.program.blocks h.portfolio.unitary ∧
      ∀ t, Runtime r.table t → ∀ other ∈ h.portfolio.rows, t ≤ other.cost := by
  obtain ⟨g,j,idx,atJ,design,_,correct,_,best⟩ := ChannelMachines.selected h.portfolio pick
  have m := List.mem_map_of_mem (f := lanes) (List.mem_of_getElem? atJ)
  rw [h.aligned] at m
  obtain ⟨w,inFamily,eq⟩ := List.mem_map.mp m
  exact ⟨g,j,w,idx,atJ,eq.symm,sound inFamily,design,correct,best⟩

theorem exhausted {f} (h : Family f) (noWinner : choose h.portfolio.rows = none) :
    ∀ w, Fits h.slots h.budget w → ∃ g ∈ h.portfolio.inputs, lanes g = some w ∧
      ∃ proof, checkCut h.portfolio.source g.input = .ok proof := by
  intro w fit
  obtain ⟨g,mem,eq⟩ := covers h fit
  exact ⟨g,mem,eq,ChannelMachines.exhausted h.portfolio noWinner g mem⟩

theorem impossible {f} (h : Family f) (empty : h.portfolio.inputs = []) :
    ∀ w, ¬ Fits h.slots h.budget w := by
  intro w fit
  obtain ⟨g,m,_⟩ := covers h fit
  simp [empty] at m

def Family.report {f} (h : Family f) : Json := Id.run do
  let p := h.portfolio
  let win := choose p.rows
  let w := win.bind fun (_,i) ↦ ((owners p.inputs)[i]?).bind fun (g,_) ↦ lanes g
  let mut result := p.report
  if p.inputs.isEmpty then result := result.setObjVal! "status" (toJson "infeasible-budget")
  let thm := if p.inputs.isEmpty then toString ``impossible else if win.isSome then toString ``selected else toString ``exhausted
  result := result.setObjVal! "theorem" (toJson thm)
  result := result.setObjVal! "budget" (toJson h.budget)
  result := result.setObjVal! "wirings" (toJson p.inputs.length)
  return result.setObjVal! "selectedFactoryLanes" (toJson w)

def verifyFile (f : Json) : Except String Json := do return (← read f).report

theorem accepted {f receipt} (ok : verifyFile f = .ok receipt) :
    ∃ h : Family f, read f = .ok h ∧ receipt = h.report := by
  cases hr : read f with
  | error e => simp [verifyFile, hr, Bind.bind, Except.bind] at ok
  | ok h => exact ⟨h,rfl,by simpa [verifyFile, hr, Bind.bind, Except.bind, Pure.pure, Except.pure] using ok.symm⟩

end QCCD.Distributed.ChannelWirings

open Lean QCCD.Distributed.ChannelWirings in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CHANNEL_WIRINGS" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
