import TraceCover

/-! Every physically composable trace cover implements its source, independently of its price. -/
namespace QCCD.Distributed.TraceCover

open QCCD.Dynamic.TimeOrder QCCD.OpenQASM LibraryLanguage PlacementCover NetworkCircuit

private def remaining (src : Word) (indices : List Nat) := indices.filterMap (fun i ↦ src[i]?)

private theorem remaining_initial (src : Word) : remaining src (initial src).pending = src := by
  induction src with
  | nil => rfl
  | cons g gs ih =>
    change (List.range (gs.length+1)).filterMap _ = _
    rw [List.range_succ_eq_map]
    simpa [remaining,initial,List.filterMap_map,Function.comp_def] using congrArg (g :: ·) ih

private theorem prefix_order {xs ys : Word} (prefixGates : Word) (h : Commutes Independent xs ys) :
    Commutes Independent (prefixGates ++ xs) (prefixGates ++ ys) := by
  induction prefixGates with
  | nil => exact h
  | cons g gs ih => exact ih.cons g

private theorem ready_order {src want pending tail} (h : Ready src want pending tail) :
    Commutes Independent (remaining src pending) (want :: remaining src tail) := by
  induction h with
  | first found => simp [remaining,found,Commutes.refl]
  | @skip i rest tail g found free _ ih =>
    simpa [remaining,found] using (ih.cons g).trans (.swap [] g _ _ free)

private theorem issued_order {src pending word tail} (h : Issues src pending word tail) :
    Commutes Independent (remaining src pending) (word ++ remaining src tail) := by
  induction h with
  | nil => exact .refl _
  | cons first _ ih => exact (ready_order first).trans (ih.cons _)

private theorem next_issues {lib src s b t} (edge : next lib src s b = some t) :
    Issues src s.pending b.gates t.pending := by
  apply (block_exact ..).mp
  cases prev : s.previous with
  | none =>
    cases doneEq : b.gates.foldlM (fun ps g ↦ takeGate src g ps) s.pending <;>
      simp_all [next]
    exact congrArg State.pending edge
  | some k =>
    cases get : lib[k]? with
    | none => simp [next,prev,get] at edge
    | some a =>
      cases join : joins (some a) b <;>
        cases doneEq : b.gates.foldlM (fun ps g ↦ takeGate src g ps) s.pending <;>
        simp_all [next]
      exact congrArg State.pending edge

theorem all_paths_preserve_order {lib src s path} (run : Path lib src s path) :
    Commutes Independent (remaining src s.pending) (gates path) := by
  induction run with
  | done doneEq => simp [doneEq, remaining,gates,Commutes.refl]
  | @step s t b tail mem edge _ ih =>
    exact (issued_order (next_issues edge)).trans (prefix_order b.gates ih)

open private members from TraceCover in
open private decode from LibraryController in
open private ideal_order from NetworkCircuit in
theorem every_cover_channel {d p src path} (tables : List (NativeSequence.Bank d p))
    (lib : List Entry) (aligned : LibraryController.Aligned tables lib)
    (run : Path (catalog tables lib) src (initial src) path) :
    ∃ bs, LibraryController.selectBanks tables path = some bs ∧
      NativeSequence.cost bs = cost path ∧ LibraryController.Implements bs src := by
  obtain ⟨bs,sel,spelled,priced⟩ := decode tables aligned path (members run)
  have ordered := all_paths_preserve_order run
  rw [remaining_initial] at ordered
  refine ⟨bs,sel,priced,?_⟩
  intro sign service extra env initialState clean
  rw [NativeSequence.complete_channel bs sign service extra env initialState clean,spelled]
  exact (ideal_order env ordered initialState.quantum).symm

/-- From a checked minimum and a legal path alone, obtain the optimal signed native channel. -/
theorem optimal_cover_channel {d p src path rows} (tables : List (NativeSequence.Bank d p))
    (lib : List Entry) (aligned : LibraryController.Aligned tables lib)
    (bounds : checked (catalog tables lib) src rows = true)
    (run : Path (catalog tables lib) src (initial src) path)
    (tight : value rows (initial src) = some (cost path)) :
    ∃ bs, LibraryController.selectBanks tables path = some bs ∧
      (∀ other, Path (catalog tables lib) src (initial src) other → NativeSequence.cost bs ≤ cost other) ∧
      LibraryController.Implements bs src := by
  have ordered := all_paths_preserve_order run
  rw [remaining_initial] at ordered
  exact compiled_channel tables lib aligned bounds run tight ordered

end QCCD.Distributed.TraceCover
