import FactoryProjection
import QCCD.Dynamic.Quantum

/-! A heralded mixed factory output on two named ions of the computation register. -/
namespace QCCD.Distributed.NetworkFactory

open QCCD.Native.Quantum QCCD.Dynamic FactoryProjection Matrix
open scoped Kronecker

abbrev PairMatrix := Matrix (Fin 4) (Fin 4) ℂ

def bits (i : Fin 4) : Bits := (hiBit i == 1, loBit i == 1)

/-- The successful insertion has input support on the empty slot pair. The signed Bell
amplitudes are the columns of the factory's independently specified H/CX/X/(Z) packet. -/
noncomputable def insertion (negative : Bool) : PairMatrix := fun i j ↦
  if j = 0 then (normAmp : ℂ) * bell negative (bits i) else 0

def vacuum : PairMatrix := fun i j ↦ if i = 0 ∧ j = 0 then 1 else 0

private theorem prepared_entry (s : Bool) (i j : Fin 4) :
    densityAction (insertion s) vacuum i j = (1/2 : ℂ) * density (bell s) (bits i) (bits j) := by
  have norm : normAmp * normAmp = 1/2 := by
    unfold normAmp
    nlinarith [Real.sq_sqrt (by norm_num : (0 : ℝ) ≤ 2)]
  have normC : (normAmp : ℂ) * normAmp = 1/2 := by rw [← Complex.ofReal_mul,norm]; norm_num
  have first (k : Fin 4) : (insertion s * vacuum) i k = if k = 0 then insertion s i 0 else 0 := by
    by_cases h : k = 0 <;> simp [Matrix.mul_apply, vacuum,h]
  rw [densityAction, Matrix.mul_apply]
  simp only [first, Matrix.conjTranspose_apply, ite_mul, zero_mul, Finset.sum_ite_eq', Finset.mem_univ,
    if_true, insertion, Complex.star_def, map_mul, Complex.conj_ofReal, density]
  linear_combination (bell s (bits i) * (starRingEnd ℂ) (bell s (bits j))) * normC

/-- The two ions enter in |00>; the spectator matrix can contain arbitrary data and references. -/
noncomputable def joint {n} (a b : Fin n) (p : PairMatrix) (rest : Matrix (Spectators a b) (Spectators a b) ℂ) :=
  (p ⊗ₖ rest).submatrix (splitPair a b) (splitPair a b)

private theorem joint_action {n} (a b : Fin n) (ne : a ≠ b) (u p : PairMatrix)
    (rest : Matrix (Spectators a b) (Spectators a b) ℂ) :
    densityAction (embed2 a b u) (joint a b p rest) = joint a b (densityAction u p) rest := by
  let e := splitPairEquiv a b ne
  let I : Matrix (Spectators a b) (Spectators a b) ℂ := 1
  change (u ⊗ₖ I).submatrix e e * (p ⊗ₖ rest).submatrix e e *
    ((u ⊗ₖ I).submatrix e e)ᴴ = ((u * p * uᴴ) ⊗ₖ rest).submatrix e e
  rw [Matrix.conjTranspose_submatrix, Matrix.conjTranspose_kronecker, Matrix.submatrix_mul_equiv,
    ← Matrix.mul_kronecker_mul, Matrix.submatrix_mul_equiv, ← Matrix.mul_kronecker_mul]
  simp [I]

noncomputable def prepare (n a b : Nat) (negative : Bool) (s : Quantum.State n) : Quantum.State n :=
  if valid : a < n ∧ b < n ∧ a ≠ b then
    s.map (Quantum.unitaryBranch (embed2 ⟨a,valid.1⟩ ⟨b,valid.2.1⟩ (insertion negative)))
  else s

/-- The unnormalized accepted output of the two raw mixed pairs is exactly the successful
network injection times its herald probability, on any clean slots and spectator state. -/
theorem accepted_joint {n} (a b : Fin n) (ne : a ≠ b) (gc gt : ℝ) (sc st : Bool)
    (phase : ℂ) (unit : phase * star phase = 1) (rest : Matrix (Spectators a b) (Spectators a b) ℂ)
    (c : Quantum.Classical) (latched : Bool) :
    let branch : Quantum.Branch n := ⟨c,latched,joint a b vacuum rest⟩
    ∃ output, prepare n a.val b.val (xor sc st) [branch] = [output] ∧
      joint a b (fun i j ↦ acceptedDensity gc gt sc st phase (bits i) (bits j)) rest =
        (gc*gt/2 : ℂ) • output.quantum := by
  dsimp only
  have distinct : a.val ≠ b.val := fun h ↦ ne (Fin.ext h)
  rw [prepare, dif_pos (show a.val < n ∧ b.val < n ∧ a.val ≠ b.val from ⟨a.isLt,b.isLt,distinct⟩)]
  refine ⟨_,rfl,?_⟩
  change _ = _ • densityAction (embed2 a b (insertion _)) (joint a b vacuum rest)
  rw [joint_action a b ne]
  ext x y
  simp only [joint, Matrix.submatrix_apply, Matrix.kroneckerMap_apply, Matrix.smul_apply, smul_eq_mul,
    factory_density gc gt sc st phase unit, prepared_entry]
  ring

end QCCD.Distributed.NetworkFactory
