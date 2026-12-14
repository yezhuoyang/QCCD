import LibraryCodesign
import SequenceHeat

/-! A thermal invariant for the same signed banks chosen by the portable compiler. -/
namespace QCCD.Distributed.LibraryCodesignHeat

open Lean LibraryCodesign LibraryLanguage PlacementCover NativeCoverSearch LibraryController RelayLibrary

private theorem collect {α : Type} (lib : List α) (es : List Entry)
    (inside : ∀ e ∈ es, e.key < lib.length) :
    ∃ picked, es.mapM (fun e ↦ lib[e.key]?) = some picked ∧ ∀ b ∈ picked, b ∈ lib := by
  induction es with
  | nil => exact ⟨[], rfl, by simp⟩
  | cons e es ih =>
    have bound := inside e List.mem_cons_self
    obtain ⟨tail, found, mem⟩ := ih (fun a ha ↦ inside a (List.mem_cons_of_mem _ ha))
    refine ⟨lib[e.key] :: tail, ?_, ?_⟩
    · simp [List.mapM_cons, List.getElem?_eq_getElem bound, found]
    · intro b hb
      rcases List.mem_cons.mp hb with h | h
      · subst b; exact List.getElem_mem ..
      · exact mem b h

/-- For every offered basis circuit, the winner's exact block indices select calibrated plans.
Every compatible feedback branch is gate-entry safe for arbitrary finite Bell waits. -/
theorem selected_heat_safe {R : Type} [DecidableEq R] {width}
    {machines : List (Machine width)} (nonempty : machines ≠ [])
    {source : Word} (valid : ∀ g ∈ source, g ∈ cliffordT width) {a : Choice width}
    (selected : choose machines source = some a)
    (lib : List (List (SequenceHeat.Plan R))) (size : lib.length = a.1.tables.length)
    {rate budget limit} (closed : SequenceHeat.LibraryClosed rate budget limit lib) :
    ∃ banks, a.2.path.mapM (fun e ↦ lib[e.key]?) = some banks ∧
      ∀ traces, SequenceHeat.Plays banks traces → ∀ t heat, SequenceHeat.Fits heat limit →
        ThermalSafety.Safe rate budget ⟨t, heat⟩ (SequenceHeat.joined t traces) := by
  obtain ⟨best, choice, _, correct, _⟩ := choose_correct machines nonempty source valid
  have eq := Option.some.inj (choice.symm.trans selected)
  subst best
  obtain ⟨banks, issued, mem⟩ := collect lib a.2.path (by
    intro e he
    obtain ⟨raw, member, same⟩ := List.mem_map.mp (correct.2.1.1 e he)
    have alignment := a.1.aligned raw member
    subst e
    change raw.key < lib.length
    rw [size]
    by_contra! outside
    simp [List.getElem?_eq_none outside] at alignment)
  exact ⟨banks, issued, fun traces play t heat fits ↦ SequenceHeat.library_safe closed mem play t heat fits⟩

def verifyFile (packet : Json) : Except String Json := do
  let selection ← LibraryCodesign.verifyFile packet
  let libs ← packet.getObjValAs? (List Json) "libraries"
  let thermal ← packet.getObjValAs? (List Json) "thermalLibraries"
  unless libs.length == thermal.length do throw "missing a calibrated library for a candidate machine"
  let reports ← (libs.zip thermal).mapM fun (witness, model) ↦ do
    unless (← model.getObjValAs? Bool "universalHeat") && (← model.getObjValAs? Bool "physicalSplices") do
      throw "a thermal witness must cover all spliced bank sequences"
    let signed ← model.getObjValAs? (List (List Json)) "banks"
    let bare ← signed.mapM fun bank ↦ bank.mapM fun arm ↦ do
      return Json.obj ((← arm.getObj?).erase "modules")
    unless bare == (← witness.getObjValAs? (List (List Json)) "banks") do
      throw "calibrated banks differ from the physical controllers in the hardware comparison"
    let proof ← SequenceHeat.verifyFile model
    return Json.mkObj [("theorem", ← proof.getObjVal? "theorem"), ("ions", ← proof.getObjVal? "ions"),
      ("blocks", ← proof.getObjVal? "blocks"), ("signedPrograms", ← proof.getObjVal? "signedPrograms")]
  let chosen ← selection.getObjValAs? Nat "selected"
  let rows ← selection.getObjValAs? (List Json) "programs"
  let some program := rows[chosen]? | throw "absent selected program"
  let some model := thermal[chosen]? | throw "absent selected thermal model"
  let order ← program.getObjVal? "order"
  let checkedTrace ← SequenceHeat.verifyFile ((model.setObjVal! "universalHeat" (toJson false)).setObjVal! "order" order)
  return selection.setObjVal! "selectionTheorem" (← selection.getObjVal? "theorem")
    |>.setObjVal! "selectedHeatTheorem" (← checkedTrace.getObjVal? "theorem")
    |>.setObjVal! "theorem" (toJson (toString ``selected_heat_safe))
    |>.setObjVal! "thermalLibraries" (toJson reports)

end QCCD.Distributed.LibraryCodesignHeat

open Lean QCCD.Distributed.LibraryCodesignHeat in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_LIBRARY_CODESIGN_HEAT" then
    IO.println (← IO.ofExcept ((Json.parse (← IO.FS.readFile path)).bind verifyFile)).compress
