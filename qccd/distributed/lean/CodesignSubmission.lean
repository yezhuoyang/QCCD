import NativeCodesign
import OpticalCutBinding

/-! Select an original hardware proposal after certifying the optical cuts and native clocks. -/
namespace QCCD.Distributed.CodesignSubmission

open Lean

/-- Optical cuts have no runtime. Keep original submission indices when ranking finite costs. -/
def eligible (costs : List (Option Nat)) : List (Nat × Nat) :=
  costs.zipIdx.filterMap fun (t, i) ↦ t.map fun n ↦ (i, n)

theorem eligible_iff {costs : List (Option Nat)} {i t : Nat} :
    (i, t) ∈ eligible costs ↔ (some t, i) ∈ costs.zipIdx := by
  constructor
  · intro h
    obtain ⟨⟨o,j⟩, hj, he⟩ := List.mem_filterMap.mp h
    cases o with
    | none => contradiction
    | some n =>
      simp at he
      obtain ⟨rfl,rfl⟩ := he
      exact hj
  · intro h
    exact List.mem_filterMap.mpr ⟨(some t,i),h,rfl⟩

/-- A winner comes from the submitted list and bounds every submitted finite cost. -/
theorem selected_minimum {costs : List (Option Nat)} {p : Nat × Nat}
    (h : p ∈ (eligible costs).argmin Prod.snd) :
    (some p.2, p.1) ∈ costs.zipIdx ∧
      ∀ i t, (some t, i) ∈ costs.zipIdx → p.2 ≤ t := by
  exact ⟨eligible_iff.mp (List.argmin_mem h),
    fun _ _ mem ↦ List.le_of_mem_argmin (f := Prod.snd) (eligible_iff.mpr mem) h⟩

/-- With no winner, every submitted entry has a cut. -/
theorem all_cut {costs : List (Option Nat)} (h : (eligible costs).argmin Prod.snd = none) :
    ∀ i t, (some t, i) ∉ costs.zipIdx := by
  intro i t mem
  have found := eligible_iff.mpr mem
  rw [List.argmin_eq_none.mp h] at found
  exact List.not_mem_nil found

def verifyFile (j : Json) : Except String Json := do
  let source ← j.getObjValAs? String "source"
  let bound ← j.getObjValAs? Nat "bellBoundNs"
  let inputs ← j.getObjValAs? (List Json) "inputs"
  if inputs.isEmpty then throw "empty hardware submission"
  let mut schedules : Array Json := #[]
  let mut costs : Array (Option Nat) := #[]
  for input in inputs do
    let machine ← input.getObjVal? "machine"
    match (input.getObjVal? "cut").toOption, (input.getObjVal? "schedule").toOption with
    | some cut, none =>
      let fixed := (machine.getObjVal? "homes").isOk
      let packet := ((cut.setObjVal! "machine" machine).setObjVal! "source" (toJson source)).setObjVal!
        "fixedHomes" (toJson fixed)
      let proof ← OpticalCutBinding.verifyFile packet
      unless (← proof.getObjValAs? String "status") == "infeasible" do throw "missing optical cut"
      costs := costs.push none
    | none, some schedule =>
      unless (← schedule.getObjVal? "declaredMachine") == machine do throw "different synthesis input"
      schedules := schedules.push schedule
      costs := costs.push (some (← schedule.getObjValAs? Nat "worstBlockSumNs"))
    | _, _ => throw "each submitted machine requires one schedule or one optical cut"
  let times := costs.toList
  if !schedules.isEmpty then
    let verified ← NativeCodesign.verifyFile (Json.mkObj [("source",toJson source),("bellBoundNs",toJson bound),
      ("designs",Json.arr schedules)])
    unless (← verified.getObjValAs? (List Nat) "designWorstNs") == times.reduceOption do
      throw "costs differ from the native clocks"
  match h : (eligible times).argmin Prod.snd with
  | none =>
    have _ := all_cut h
    return Json.mkObj [("selectedInput",Json.null),("worstNs",Json.null),("costs",toJson times),
      ("theorem",toJson (toString ``all_cut))]
  | some p =>
    have member : p ∈ (eligible times).argmin Prod.snd := h
    have _ := selected_minimum member
    return Json.mkObj [("selectedInput",toJson p.1),("worstNs",toJson p.2),("costs",toJson times),
      ("theorem",toJson (toString ``selected_minimum))]

end QCCD.Distributed.CodesignSubmission

open Lean QCCD.Distributed.CodesignSubmission in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_CODESIGN_SUBMISSION" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
