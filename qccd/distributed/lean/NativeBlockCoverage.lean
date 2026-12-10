import NativeBlockMachines

/-! Every original hardware submission keeps its index and a checked disposition. -/
namespace QCCD.Distributed.NativeBlockCoverage

open Lean NativeBlockMachines BlockLimitedMachines ChannelProfile

private theorem jsonList (xs : List Json) :
    (fromJson? (toJson xs) : Except String (List Json)) = .ok xs := by
  change Except.map Array.toList
    ((xs.toArray.map (fun x ↦ x)).mapM (fun x ↦ Except.ok x)) = .ok xs
  have trivial : xs.mapM (fun x ↦ Except.ok (ε := String) x) = .ok xs := by
    induction xs with
    | nil => rfl
    | cons a as ih => simp [List.mapM_cons, ih, Bind.bind, Except.bind, Pure.pure, Except.pure]
  simp [trivial, Functor.map, Except.map]

private theorem mapIndex {α β : Type} (fn : α → Except String β) {xs : List α} {ys : List β}
    (ok : xs.mapM fn = .ok ys) {j : Nat} {x} (atIndex : xs[j]? = some x) :
    ∃ y, ys[j]? = some y ∧ fn x = .ok y := by
  induction xs generalizing ys j with
  | nil => simp at atIndex
  | cons a xs ih =>
    rw [List.mapM_cons] at ok
    cases ha : fn a with
    | error e => simp [ha,Bind.bind,Except.bind] at ok
    | ok b =>
      cases ht : xs.mapM fn with
      | error e => simp [ha,ht,Bind.bind,Except.bind] at ok
      | ok bs =>
        have eq : b :: bs = ys := by
          simpa [ha,ht,Bind.bind,Except.bind,Pure.pure,Except.pure] using ok
        subst ys
        cases j with
        | zero => simp at atIndex; subst x; exact ⟨b,rfl,ha⟩
        | succ j => exact ih ht atIndex

/-- At each original index the submitted JSON is transformed by its own checked seat evidence
and that same effective entry occupies the corresponding index of the ranked portfolio. -/
theorem same_index {f} (p : Checked f) {j : Nat} {x} (atIndex : p.originals[j]? = some x) :
    ∃ (g : Entry p.core.source p.core.limit) (evidence : Option Json), p.core.inputs[j]? = some g ∧
      project p.source p.limit x = .ok (g.raw,evidence) := by
  have decoded := p.core.covered
  change (fromJson? (toJson (p.projections.map Prod.fst)) : Except String (List Json)) =
    .ok (p.core.inputs.map Entry.raw) at decoded
  rw [jsonList] at decoded
  obtain ⟨⟨raw,ev⟩,entry,projected⟩ := mapIndex _ p.bound atIndex
  have aligned := congrArg (fun xs ↦ xs[j]?) (Except.ok.inj decoded)
  simp only [List.getElem?_map,entry,Option.map_some] at aligned
  cases ho : p.core.inputs[j]? with
  | none => simp [ho] at aligned
  | some g => exact ⟨g,ev,rfl,by simpa [show raw = g.raw by simpa [ho] using aligned] using projected⟩

theorem every_exclusion {f} (p : Checked f) (none : choose p.core.rows = Option.none)
    {j : Nat} {x} (submitted : p.originals[j]? = some x) :
    ∃ (g : Entry p.core.source p.core.limit) (evidence : Option Json), p.core.inputs[j]? = some g ∧
      project p.source p.limit x = .ok (g.raw,evidence) ∧
      ((∃ proof, budgetCut p.core.source p.core.limit g.raw = .ok proof) ∨
       (∃ proof, ChannelMachines.checkCut p.core.source g.raw = .ok proof)) := by
  obtain ⟨g,evidence,atIndex,projected⟩ := same_index p submitted
  exact ⟨g,evidence,atIndex,projected,
    BlockLimitedMachines.exhausted p.core none g (List.mem_of_getElem? atIndex)⟩

end QCCD.Distributed.NativeBlockCoverage
