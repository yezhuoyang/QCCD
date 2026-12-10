import QCCD.Dynamic.Independence

/-! Lift a checked local matrix to any ordered choice of distinct ions. -/
namespace QCCD.Distributed.RegisterSlice

open QCCD.Native.Quantum QCCD.Dynamic.Independence
open scoped Kronecker

abbrev Reg (n : Nat) := Matrix (Basis n) (Basis n) ℂ
abbrev Rest {k n} (f : Fin k ↪ Fin n) := {i : Fin n // i ∉ Set.range f} → Fin 2

def split {k n} (f : Fin k ↪ Fin n) (x : Basis n) : Basis k × Rest f :=
  (x ∘ f, fun i ↦ x i.val)

noncomputable def equiv {k n} (f : Fin k ↪ Fin n) : Basis n ≃ Basis k × Rest f where
  toFun := split f
  invFun p i := if h : i ∈ Set.range f then p.1 (Classical.choose h) else p.2 ⟨i,h⟩
  left_inv x := by
    funext i
    dsimp only
    split
    next h => exact congrArg x (Classical.choose_spec h)
    next => rfl
  right_inv p := by
    apply Prod.ext
    · funext j
      have h : f j ∈ Set.range f := ⟨j,rfl⟩
      simp only [split, Function.comp_apply, dif_pos h]
      exact congrArg p.1 (f.injective (Classical.choose_spec h))
    · funext i
      simp only [split, dif_neg i.property]

noncomputable def lift {k n} (f : Fin k ↪ Fin n) (A : Reg k) : Reg n :=
  (A ⊗ₖ (1 : Matrix (Rest f) (Rest f) ℂ)).submatrix (split f) (split f)

theorem lift_mul {k n} (f : Fin k ↪ Fin n) (A B : Reg k) :
    lift f (A * B) = lift f A * lift f B := by
  change ((A * B) ⊗ₖ (1 : Matrix (Rest f) (Rest f) ℂ)).submatrix (equiv f) (equiv f) = _
  rw [show lift f A = (A ⊗ₖ (1 : Matrix (Rest f) (Rest f) ℂ)).submatrix
    (equiv f) (equiv f) from rfl, show lift f B = (B ⊗ₖ (1 : Matrix (Rest f) (Rest f) ℂ)).submatrix
    (equiv f) (equiv f) from rfl, Matrix.submatrix_mul_equiv, ← Matrix.mul_kronecker_mul]
  simp

theorem lift_apply {k n} (f : Fin k ↪ Fin n) (A : Reg k) (x y : Basis n) :
    lift f A x y = A (x ∘ f) (y ∘ f) *
      (if (split f x).2 = (split f y).2 then 1 else 0) := by
  simp [lift, Matrix.kroneckerMap_apply, Matrix.one_apply, split]

private theorem agree_parts {k n} (f : Fin k ↪ Fin n) (p : Fin k → Prop)
    (q : Fin n → Prop) (inside : ∀ i, q (f i) ↔ p i)
    (outside : ∀ i, i ∉ Set.range f → q i) (x y : Basis n) :
    (∀ j, q j → x j = y j) ↔
    (∀ i, p i → x (f i) = y (f i)) ∧ (∀ j, j ∉ Set.range f → x j = y j) := by
  constructor
  · intro h
    exact ⟨fun i hi ↦ h _ ((inside i).2 hi), fun j hj ↦ h _ (outside j hj)⟩
  · rintro ⟨hin,hout⟩ j hj
    by_cases h : j ∈ Set.range f
    · obtain ⟨i,rfl⟩ := h
      exact hin i ((inside i).1 hj)
    · exact hout j h

/-- Local and global naming agree for a pulse on a selected ion. -/
theorem lift_embed1 {k n} (f : Fin k ↪ Fin n) (q : Fin k) (A : Matrix (Fin 2) (Fin 2) ℂ) :
    lift f (embed1 q A) = embed1 (f q) A := by
  classical
  ext x y
  rw [lift_apply, embed1_apply, embed1_apply]
  simp only [split, funext_iff, Subtype.forall, Function.comp_apply]
  have eqs := agree_parts f (· ≠ q) (· ≠ f q) (by simp)
    (fun j hj h ↦ hj ⟨q,h.symm⟩) x y
  simp only [eqs]
  split_ifs <;> simp_all

/-- Ordered two-ion pulses respect the same change of coordinates, including control order. -/
theorem lift_embed2 {k n} (f : Fin k ↪ Fin n) (c t : Fin k) (A : Matrix (Fin 4) (Fin 4) ℂ) :
    lift f (embed2 c t A) = embed2 (f c) (f t) A := by
  classical
  ext x y
  rw [lift_apply, embed2_apply, embed2_apply]
  simp only [split, funext_iff, Subtype.forall, Function.comp_apply]
  have eqs := agree_parts f (fun i ↦ i ≠ c ∧ i ≠ t) (fun i ↦ i ≠ f c ∧ i ≠ f t)
    (by simp) (fun j hj ↦ ⟨fun h ↦ hj ⟨c,h.symm⟩, fun h ↦ hj ⟨t,h.symm⟩⟩) x y
  simp only [eqs]
  split_ifs <;> simp_all

/-- A local equality on clean input columns gives the same global branch operator on every
state supported on those columns, including states entangled with all spectators. -/
theorem clean_action {k n} (f : Fin k ↪ Fin n) (clean : Basis k → Prop)
    (N S : Reg k) (c : ℂ) (columns : ∀ x y, clean y → N x y = c * S x y)
    (v : Reg n) (ready : ∀ y z, ¬clean (y ∘ f) → v y z = 0) :
    lift f N * v = c • (lift f S * v) := by
  classical
  ext x z
  simp only [Matrix.mul_apply, Matrix.smul_apply, smul_eq_mul, Finset.mul_sum]
  apply Finset.sum_congr rfl
  intro y _
  by_cases h : clean (y ∘ f)
  · rw [lift_apply, lift_apply, columns _ _ h]
    ring
  · simp [ready y z h]

end QCCD.Distributed.RegisterSlice
