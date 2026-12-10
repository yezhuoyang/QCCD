import FactoryReject

/-! Bounded distillation with two separately calibrated raw sources on each request. -/
namespace QCCD.Distributed.OpticalRetry

open FactoryProjection

structure Calibration (budget : Nat) where
  control : ℚ
  target : ℚ
  tries : Fin (budget+1)

def Calibration.success {budget} (c : Calibration budget) : ℚ :=
  1 - (1 - rate c.control c.target)^c.tries.val

abbrev Phase := {p : ℂ // p * star p = 1}

noncomputable def acceptedMass {cap} (c : Calibration cap) (p : Phase) (minus : Bool) : ℂ :=
  (∑ s : Bits, if xor s.1 s.2 = minus then
    FactoryReject.projected c.control c.target s.1 s.2 p.val (true,true) else 0) / 4

noncomputable def rejectedMass {cap} (c : Calibration cap) (p : Phase) : ℂ :=
  (∑ s : Bits, ∑ t ∈ Finset.univ.erase (true,true),
    FactoryReject.projected c.control c.target s.1 s.2 p.val t) / 4

theorem accept_weight {cap} (c : Calibration cap) (p : Phase) (minus : Bool) :
    acceptedMass c p minus = (rate c.control c.target : ℂ) / 2 := by
  simpa [acceptedMass,rate] using FactoryReject.signed_acceptance c.control c.target minus p.val p.2

theorem reject_weight {cap} (c : Calibration cap) (p : Phase) :
    rejectedMass c p = 1 - (rate c.control c.target : ℂ) := by
  have each (s : Bits) := FactoryReject.discarded_rejection (1 : ℂ)
    c.control c.target s.1 s.2 p.val p.2
  simp only [smul_eq_mul,mul_one] at each
  simp [rejectedMass,each,rate]
  ring

/-- Each trial branches on its raw four-ion projection. The continuation can depend
on both the number of rejected attempts and the actual surviving Bell sign. -/
noncomputable def trials {S : Type} [AddCommMonoid S] [Module ℂ S] {cap}
    (c : Calibration cap) : (k : Nat) → (Fin k → Phase) → (Fin k → Bool → S) → S
  | 0, _, _ => 0
  | k+1, phase, cont =>
    acceptedMass c (phase 0) false • cont 0 false + acceptedMass c (phase 0) true • cont 0 true +
      rejectedMass c (phase 0) • trials c k (fun i ↦ phase i.succ) (fun i ↦ cont i.succ)

theorem complete_trials {S : Type} [AddCommMonoid S] [Module ℂ S] {cap}
    (c : Calibration cap) (k : Nat) (phase : Fin k → Phase) (v : S) :
    trials c k phase (fun _ _ ↦ v) = (1-(1-(rate c.control c.target : ℂ))^k) • v := by
  induction k with
  | zero => simp [trials]
  | succ k ih =>
    rw [trials,ih,accept_weight,accept_weight,reject_weight,smul_smul,← add_smul,← add_smul,pow_succ]
    congr 1
    ring

def probability {cap} : (n : Nat) → (Fin n → Calibration cap) → ℚ
  | 0, _ => 1
  | n+1, plan => (plan 0).success * probability n (fun i ↦ plan i.succ)

end QCCD.Distributed.OpticalRetry
