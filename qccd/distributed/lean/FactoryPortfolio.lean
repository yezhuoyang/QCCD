import FactoryBudget
import RailSeatSubmission

namespace QCCD.Distributed.FactoryPortfolio
open Lean FactoryBudget CodesignSubmission

abbrev Wiring := List (List Nat)

private theorem represented {slots budget wiring} {costs : List (Option Nat)}
    (aligned : costs.length = (wirings slots budget).length) (legal : Fits slots budget wiring) :
    ∃ (i : Nat) (c : Option Nat), (wirings slots budget)[i]? = some wiring ∧ costs[i]? = some c := by
  obtain ⟨i,hi,eq⟩ := List.mem_iff_getElem.mp (complete legal)
  have hc : i < costs.length := by omega
  exact ⟨i, costs[i], List.getElem?_eq_some_iff.mpr ⟨hi,eq⟩, List.getElem?_eq_getElem hc⟩

/-- The selected wiring fits the original budget. Every legal wiring is accounted for by
an infeasibility entry or a native cost at least as large as the selected cost. -/
theorem selected_wiring {slots budget} {costs : List (Option Nat)} {p : Nat × Nat}
    (aligned : costs.length = (wirings slots budget).length)
    (pick : p ∈ (eligible costs).argmin Prod.snd) :
    (∃ w, (wirings slots budget)[p.1]? = some w ∧ Fits slots budget w ∧
      costs[p.1]? = some (some p.2)) ∧
    ∀ w, Fits slots budget w → ∃ (i : Nat) (c : Option Nat), (wirings slots budget)[i]? = some w ∧
      costs[i]? = some c ∧ ∀ t, c = some t → p.2 ≤ t := by
  obtain ⟨hit,lower⟩ := selected_minimum pick
  have cost := List.mem_zipIdx_iff_getElem?.mp hit
  obtain ⟨hc,_⟩ := List.getElem?_eq_some_iff.mp cost
  have hw : p.1 < (wirings slots budget).length := aligned ▸ hc
  refine ⟨⟨_,List.getElem?_eq_getElem hw,sound (List.getElem_mem hw),cost⟩,?_⟩
  intro w valid
  obtain ⟨i,c,entry,value⟩ := represented aligned valid
  exact ⟨i,c,entry,value,fun t eq ↦ lower i t (List.mem_zipIdx_iff_getElem?.mpr (eq ▸ value))⟩

/-- If no native cost is eligible, every legal wiring occurs at a checked cut. This
also covers impossible lane budgets, whose family is empty. -/
theorem no_finite_wiring {slots budget} {costs : List (Option Nat)}
    (aligned : costs.length = (wirings slots budget).length)
    (pick : (eligible costs).argmin Prod.snd = none) :
    ∀ w, Fits slots budget w → ∃ i : Nat, (wirings slots budget)[i]? = some w ∧ costs[i]? = some none := by
  intro w valid
  obtain ⟨i,c,entry,value⟩ := represented aligned valid
  cases c with
  | none => exact ⟨i,entry,value⟩
  | some t => exact False.elim (all_cut pick i t (List.mem_zipIdx_iff_getElem?.mpr value))

def verifyFile (j : Json) : Except String Json := do
  let template ← j.getObjVal? "template"
  let budget ← j.getObjValAs? Nat "budget"
  let slots ← template.getObjValAs? (List Nat) "slots"
  let inputs ← j.getObjValAs? (List Json) "inputs"
  let machines ← inputs.mapM (·.getObjVal? "machine")
  let family ← FactoryBudget.verifyFile (j.setObjVal! "machines" (toJson machines))
  let ws := wirings slots budget
  let _ ← j.getObjValAs? Nat "bellBoundNs"
  let native ← if inputs.isEmpty then do
      let _ ← EndpointSemantics.normalizedGates (← j.getObjValAs? String "source") true
      pure (Json.mkObj [("costs", .arr #[]), ("selectedInput", .null), ("worstNs", .null)])
    else RailSeatSubmission.verifyFile j
  let costs ← native.getObjValAs? (List (Option Nat)) "costs"
  if aligned : costs.length = ws.length then
    let pick := (eligible costs).argmin Prod.snd
    unless pick.map Prod.fst == (← native.getObjValAs? (Option Nat) "selectedInput") &&
           pick.map Prod.snd == (← native.getObjValAs? (Option Nat) "worstNs") do
      throw "native ranking differs from the wiring order"
    let report := Json.mkObj [("wirings", toJson ws.length), ("budget", toJson budget),
      ("costs", toJson costs), ("selectedInput", toJson (pick.map Prod.fst)),
      ("worstNs", toJson (pick.map Prod.snd)), ("selectedFactoryLanes", toJson (pick.bind (ws[·.1]?))),
      ("coverageTheorem", ← family.getObjVal? "theorem")]
    match h : (eligible costs).argmin Prod.snd with
    | none =>
      have _ := no_finite_wiring (slots := slots) (budget := budget) aligned h
      return report.setObjVal! "theorem" (toJson (toString ``no_finite_wiring))
    | some p =>
      have _ := selected_wiring (slots := slots) (budget := budget) aligned
        (show p ∈ (eligible costs).argmin Prod.snd from h)
      return report.setObjVal! "theorem" (toJson (toString ``selected_wiring))
  throw "native costs do not cover the wiring family"

end QCCD.Distributed.FactoryPortfolio

open Lean QCCD.Distributed.FactoryPortfolio in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_FACTORY_PORTFOLIO" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
