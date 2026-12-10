import FactoryProjection
import QCCD.Native.Quantum.MultiIon

/-! Partial trace of discarded factory ions after an unsuccessful bilateral readout.
The two fresh raw pairs are independent of the spectator state, which may include
entanglement between data and references. -/
namespace QCCD.Distributed.FactoryReject

open FactoryProjection

noncomputable def mass (v : Bits → ℂ) := ∑ c, density v c c

private theorem norm_square : (normAmp : ℂ) * normAmp = 1/2 := by
  have h : normAmp * normAmp = 1/2 := by
    unfold normAmp
    nlinarith [Real.sq_sqrt (by norm_num : (0 : ℝ) ≤ 2)]
  rw [← Complex.ofReal_mul, h]
  norm_num

theorem raw_mass (bad minus : Bool) (p : ℂ) (unit : p * star p = 1) :
    mass (raw bad minus p) = 1 := by
  change p * (starRingEnd ℂ) p = 1 at unit
  cases bad <;> cases minus <;>
    simp [mass,Fintype.sum_prod_type,density,raw,sign,map_mul] <;>
    first | (ring_nf; linear_combination (normAmp : ℂ)^2 * unit + 2 * norm_square)

noncomputable def readout (f g : Bits → ℂ) (t : Bits) := mass (fun c ↦ bilateral f g c t)

theorem total_readout (f g : Bits → ℂ) : ∑ t, readout f g t = mass f * mass g := by
  simp [readout,mass,Fintype.sum_prod_type,density,bilateral,Bool.xor]
  ring

noncomputable def projected (gc gt : ℝ) (sc st : Bool) (p : ℂ) (t : Bits) : ℂ :=
  let term := fun bc bt ↦ readout (raw bc sc p) (raw bt st p) t
  (gc*gt : ℂ) * term false false + ((1-gc)*gt : ℂ) * term true false +
  (gc*(1-gt) : ℂ) * term false true + ((1-gc)*(1-gt) : ℂ) * term true true

private theorem total (gc gt : ℝ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) :
    ∑ t, projected gc gt sc st p t = 1 := by
  simp [projected,Finset.sum_add_distrib,← Finset.mul_sum,total_readout,raw_mass _ _ _ unit]
  ring

private theorem accepted_mass (gc gt : ℝ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) :
    projected gc gt sc st p (true,true) = (gc*gt/2 : ℂ) := by
  simpa [projected,readout,mass,acceptedDensity,accepted,Finset.sum_add_distrib,← Finset.mul_sum]
    using factory_probability gc gt sc st p unit

/-- With independently uniform raw signs, each surviving Bell sign has half the
total accepted trace. This remains true at every common unit optical phase. -/
theorem signed_acceptance (gc gt : ℝ) (minus : Bool) (p : ℂ) (unit : p * star p = 1) :
    (∑ s : Bits, if xor s.1 s.2 = minus then projected gc gt s.1 s.2 p (true,true) else 0) / 4 =
      (gc*gt/2 : ℂ) / 2 := by
  cases minus <;> simp [Fintype.sum_prod_type, accepted_mass _ _ _ _ _ unit, Bool.xor] <;> ring

/-- The trace over both work pairs after any rejected outcome preserves arbitrary
spectators up to the rejection probability. Thus fresh isolated attempts may retry. -/
theorem discarded_rejection {S : Type} [AddCommMonoid S] [Module ℂ S] (rest : S)
    (gc gt : ℝ) (sc st : Bool) (p : ℂ) (unit : p * star p = 1) :
    (∑ t ∈ Finset.univ.erase (true,true), projected gc gt sc st p t • rest) =
      (1-(gc*gt/2 : ℂ)) • rest := by
  rw [← Finset.sum_smul]
  congr 1
  have all := Finset.sum_erase_add (s := (Finset.univ : Finset Bits))
    (f := projected gc gt sc st p) (Finset.mem_univ (true,true))
  rw [total _ _ _ _ _ unit, accepted_mass _ _ _ _ _ unit] at all
  linear_combination all

noncomputable def survivingDensity (gc gt : ℝ) (sc st : Bool) (p : ℂ) (t : Bits)
    (x y : Bits) : ℂ :=
  let branch := fun bc bt ↦ density (fun c ↦ bilateral (raw bc sc p) (raw bt st p) c t) x y
  (gc*gt : ℂ) * branch false false + ((1-gc)*gt : ℂ) * branch true false +
    (gc*(1-gt) : ℂ) * branch false true + ((1-gc)*(1-gt) : ℂ) * branch true true

private theorem control_trace (gc gt : ℝ) (sc st : Bool) (p : ℂ) (t : Bits) :
    ∑ c, survivingDensity gc gt sc st p t c c = projected gc gt sc st p t := by
  simp [survivingDensity,projected,readout,mass,Finset.sum_add_distrib,← Finset.mul_sum]

open QCCD.Native.Quantum in
/-- Trace the post-measurement factory factors out of their tensor product with
the data and reference density. All three rejected readouts are included. -/
theorem rejected_spectators {n : Nat} (rest : RegisterDensity n) (gc gt : ℝ) (sc st : Bool)
    (p : ℂ) (unit : p * star p = 1) :
    (fun (x y : Basis n) ↦ ∑ t ∈ Finset.univ.erase (true,true),
      ∑ c, survivingDensity gc gt sc st p t c c * rest x y : RegisterDensity n) =
      (1-(gc*gt/2 : ℂ)) • rest := by
  funext x y
  simp only [← Finset.sum_mul, control_trace, Matrix.smul_apply, smul_eq_mul]
  simpa only [smul_eq_mul, ← Finset.sum_mul] using
    discarded_rejection (rest x y) gc gt sc st p unit

structure OpticalInput where
  controlMinus : Bool
  targetMinus : Bool
  phase : ℂ
  unitPhase : phase * star phase = 1

open QCCD.Native.Quantum in
noncomputable def rejectOnce {n} (gc gt : ℝ) (rest : RegisterDensity n)
    (draw : OpticalInput) : RegisterDensity n := fun x y ↦
  ∑ t ∈ Finset.univ.erase (true,true),
    ∑ c, survivingDensity gc gt draw.controlMinus draw.targetMinus draw.phase t c c * rest x y

open QCCD.Native.Quantum in
/-- On exhaustion of any finite sequence of isolated attempts, all untouched
data and references retain their state, weighted by the probability of exhaustion. -/
theorem exhausted_spectators {n} (gc gt : ℝ) (rest : RegisterDensity n) (draws : List OpticalInput) :
    draws.foldl (rejectOnce gc gt) rest = (1-(gc*gt/2 : ℂ))^draws.length • rest := by
  induction draws generalizing rest with
  | nil => simp
  | cons draw draws ih =>
    have one : rejectOnce gc gt rest draw = (1-(gc*gt/2 : ℂ)) • rest :=
      rejected_spectators rest gc gt draw.controlMinus draw.targetMinus draw.phase draw.unitPhase
    rw [List.foldl_cons, ih, one, smul_smul, List.length_cons, pow_succ]

end QCCD.Distributed.FactoryReject
