import RawExecution
import QCCD.Native.Quantum.Decompose

/-! Relate the exact raw angle before and after reducing it to the decoder's eight residues. -/
namespace QCCD.Distributed.RawPulseSemantics

open QCCD.OpenQASM QCCD.Native.Quantum SymbolicAngle

noncomputable def canonical (k : ℤ) : ℝ := ((k % 8).toNat : ℝ) * Real.pi / 4

private theorem split_angle (k : ℤ) :
    (k : ℝ) * Real.pi / 4 = canonical k + (k / 8 : ℤ) * (2 * Real.pi) := by
  have hm : 0 ≤ k % 8 := Int.emod_nonneg _ (by decide)
  have h : ((k % 8).toNat : ℝ) + 8 * ((k / 8 : ℤ) : ℝ) = k := by
    exact_mod_cast (show ((k % 8).toNat : ℤ) + 8 * (k / 8) = k by omega)
  unfold canonical
  linear_combination Real.pi / 4 * -h

private theorem half_angle (k : ℤ) :
    ((k : ℝ) * Real.pi / 4) / 2 = canonical k / 2 + (k / 8 : ℤ) * Real.pi := by
  rw [split_angle]; ring

noncomputable def sign (k : ℤ) : ℂ := (((-1 : ℝ) ^ (k / 8) : ℝ) : ℂ)

theorem sign_ne_zero (k : ℤ) : sign k ≠ 0 := by
  unfold sign
  exact_mod_cast (zpow_ne_zero (k / 8) (by norm_num : (-1 : ℝ) ≠ 0))

private theorem axis_period (k : ℤ) :
    axis ((k : ℝ) * Real.pi / 4) = axis (canonical k) := by
  rw [split_angle]
  simp only [axis, Real.cos_add_int_mul_two_pi, Real.sin_add_int_mul_two_pi]

/-- The raw QCCDCert R matrix loses only this nonzero global sign on reduction modulo 2π. -/
theorem raw_R_canonical {theta phi : Expr} (t : Eighths theta) (p : Eighths phi) (env) :
    R (theta.denote env) (phi.denote env) =
      sign t.count • R (canonical t.count) (canonical p.count) := by
  rw [t.exactAngle env, p.exactAngle env]
  simp only [R, axis_period, half_angle, Real.cos_add_int_mul_pi, Real.sin_add_int_mul_pi,
    Complex.ofReal_mul, sign, smul_sub, smul_smul]
  congr 2
  ring

/-- The same sign rule holds for QCCDCert's MS matrix on its two addressed ions. -/
theorem raw_MS_canonical {theta : Expr} (t : Eighths theta) (env) :
    MS (theta.denote env) = sign t.count • MS (canonical t.count) := by
  rw [t.exactAngle env]
  simp only [MS, half_angle, Real.cos_add_int_mul_pi, Real.sin_add_int_mul_pi,
    Complex.ofReal_mul, sign, smul_sub, smul_smul]
  congr 2
  ring

/-- The four unnormalized rotations used by the Gaussian-integer column interpreter. -/
noncomputable def quarterTable {n : Nat} (k : Fin 4) (A : Matrix (Fin n) (Fin n) ℂ) :=
  match k.val with
  | 0 => 1
  | 1 => 1 - Complex.I • A
  | 2 => A
  | _ => 1 + Complex.I • A

noncomputable def scale (k : Fin 4) : ℂ :=
  match k.val with
  | 0 => 1
  | 1 => (Real.cos (Real.pi / 4) : ℝ)
  | 2 => -Complex.I
  | _ => -(Real.cos (Real.pi / 4) : ℝ)

theorem scale_ne_zero (k : Fin 4) : scale k ≠ 0 := by
  fin_cases k <;> simp [scale, Complex.I_ne_zero]

theorem quarter_rotation {n : Nat} (A : Matrix (Fin n) (Fin n) ℂ) (k : Fin 4) :
    (Real.cos ((k.val : ℝ)*Real.pi/4) : ℂ) • (1 : Matrix (Fin n) (Fin n) ℂ) -
      (Complex.I * (Real.sin ((k.val : ℝ)*Real.pi/4) : ℂ)) • A =
      scale k • quarterTable k A := by
  have hs : Real.sin (Real.pi / 4) = Real.cos (Real.pi / 4) := by
    rw [Real.sin_pi_div_four, Real.cos_pi_div_four]
  fin_cases k <;> ext i j <;>
    norm_num [scale, quarterTable, show 2*Real.pi/4 = Real.pi/2 by ring,
      show 3*Real.pi/4 = Real.pi-Real.pi/4 by ring, Real.sin_pi_sub, Real.cos_pi_sub, hs,
      Matrix.smul_apply, smul_eq_mul] <;> ring

private def msEntry (k : Fin 4) (r c : Fin 4) : NativeBranch.Amp :=
  let swap (i : Fin 4) := 2 * (i.val % 2) + i.val / 2
  let op : NativeBranch.Op := ⟨"MS",0,1,k.val,0⟩
  (NativeBranch.column 2 (swap c) [op])[swap r]!

private theorem ms_entries (k r c : Fin 4) :
    msEntry k r c =
      (if r = c ∧ k.val ≠ 2 then (1,0)
       else if r.val+c.val = 3 then [(0,0),(0,-1),(1,0),(0,1)][k.val]!
       else (0,0)) := by decide +kernel +revert

/-- Exact local matrix used by the distributed pulse interpreter, in QCCDCert operand order. -/
noncomputable def encodedMS (k : Fin 4) : Matrix (Fin 4) (Fin 4) ℂ := fun r c ↦
  ⟨(msEntry k r c).1, (msEntry k r c).2⟩

theorem encodedMS_table (k : Fin 4) : encodedMS k = quarterTable k XX := by
  ext r c
  simp only [encodedMS, ms_entries]
  fin_cases k <;> fin_cases r <;> fin_cases c <;>
    norm_num [quarterTable, XX, kron, PX, hiBit, loBit, Complex.ext_iff, Matrix.one_apply]

/-- All four MS packets implement QCCDCert's analytic matrix up to one nonzero factor. -/
theorem MS_quarter (k : Fin 4) :
    MS ((k.val : ℝ)*Real.pi/2) = scale k • encodedMS k := by
  rw [encodedMS_table, MS, show (k.val : ℝ)*Real.pi/2/2 = k.val*Real.pi/4 by ring]
  exact quarter_rotation XX k

private def unaryEntry (code : List NativeBranch.Op) (r c : Fin 2) :=
  (NativeBranch.column 1 c.val code)[r.val]!

noncomputable def encodedUnary (code : List NativeBranch.Op) : Matrix (Fin 2) (Fin 2) ℂ :=
  fun r c ↦ ⟨(unaryEntry code r c).1, (unaryEntry code r c).2⟩

def rotation (k a : Fin 4) : List NativeBranch.Op := [⟨"R",0,0,k.val,a.val⟩]

private theorem r_entries (k a : Fin 4) (r c : Fin 2) :
    unaryEntry (rotation k a) r c =
      (if r = c then (if k.val = 2 then (0,0) else (1,0)) else
        NativeBranch.phase (if r.val = 1 then a.val else 4-a.val)
          ([(0,0),(0,-1),(1,0),(0,1)][k.val]!)) := by decide +kernel +revert

noncomputable def quarterAxis (a : Fin 4) : Matrix (Fin 2) (Fin 2) ℂ :=
  match a.val with
  | 0 => PX
  | 1 => PY
  | 2 => -PX
  | _ => -PY

private theorem axis_quarter (a : Fin 4) : axis (a.val*Real.pi/2) = quarterAxis a := by
  fin_cases a <;>
    norm_num [axis, quarterAxis, show 3*Real.pi/2 = Real.pi+Real.pi/2 by ring,
      Real.cos_add, Real.sin_add] <;> ext i j <;> simp [Matrix.smul_apply, smul_eq_mul]

theorem encodedR_table (k a : Fin 4) :
    encodedUnary (rotation k a) = quarterTable k (quarterAxis a) := by
  ext r c
  simp only [encodedUnary, r_entries]
  fin_cases k <;> fin_cases a <;> fin_cases r <;> fin_cases c <;>
    norm_num [NativeBranch.phase, quarterAxis, quarterTable, PX, PY, Complex.ext_iff,
      Matrix.one_apply] <;> exact ⟨rfl,rfl⟩

/-- All addressed quarter-axis R packets have the QCCDCert ideal local matrix up to scale. -/
theorem R_quarter (k a : Fin 4) :
    R (k.val*Real.pi/2) (a.val*Real.pi/2) = scale k • encodedUnary (rotation k a) := by
  rw [encodedR_table, R, axis_quarter, show (k.val : ℝ)*Real.pi/2/2 = k.val*Real.pi/4 by ring]
  exact quarter_rotation (quarterAxis a) k

def diagonal (a : Fin 4) : List NativeBranch.Op :=
  [⟨"X",0,0,0,0⟩, ⟨if a.val % 2 = 0 then "S" else "S_DAG",0,0,0,0⟩]

private theorem diag_entries (a : Fin 4) (r c : Fin 2) :
    unaryEntry (diagonal a) r c = (if r = c then (0,0) else if r.val = 0 then (1,0)
      else (0, if a.val % 2 = 0 then 1 else -1)) := by decide +kernel +revert

noncomputable def oddAxis (a : Fin 4) : ℝ := ((2*a.val+1 : ℕ) : ℝ)*Real.pi/4

private theorem phase_ratio (a : Fin 4) :
    Complex.exp ((oddAxis a : ℂ)*Complex.I) =
      Complex.exp (-(oddAxis a : ℂ)*Complex.I) *
      (if a.val % 2 = 0 then Complex.I else -Complex.I) := by
  let z := (oddAxis a : ℂ)*Complex.I
  have h : 2*z = (↑(2*a.val+1 : ℕ) : ℂ) * (((Real.pi/2 : ℝ) : ℂ)*Complex.I) := by
    dsimp [z, oddAxis]; push_cast; ring
  have phase : Complex.exp (2*z) = (if a.val % 2 = 0 then Complex.I else -Complex.I) := by
    rw [h, Complex.exp_nat_mul, exp_pi_div_two_mul_I]
    fin_cases a <;> norm_num [pow_succ, Complex.I_mul_I]
  rw [← phase, ← Complex.exp_add]
  congr 1
  dsimp [z]; ring

noncomputable def diagonalScale (a : Fin 4) : ℂ :=
  -Complex.I * Complex.exp (-(oddAxis a : ℂ)*Complex.I)

theorem diagonalScale_ne_zero (a : Fin 4) : diagonalScale a ≠ 0 := by
  exact mul_ne_zero (neg_ne_zero.mpr Complex.I_ne_zero) (Complex.exp_ne_zero _)

/-- A π pulse on each odd π/4 axis is exactly the decoded X followed by S or its inverse,
including the relative phase on the two possible data inputs. -/
theorem R_diagonal (a : Fin 4) :
    R Real.pi (oddAxis a) = diagonalScale a • encodedUnary (diagonal a) := by
  rw [R_eq]
  ext r c
  simp only [encodedUnary, diag_entries, Matrix.smul_apply, smul_eq_mul, diagonalScale,
    Real.sin_pi_div_two, Real.cos_pi_div_two, Complex.ofReal_one, Complex.ofReal_zero, mul_one]
  fin_cases r <;> fin_cases c <;> simp [phase_ratio a] <;>
    (try split_ifs) <;> simp [Complex.ext_iff]

@[local simp] private theorem pure_ok {α} (x : α) : (pure x : Except String α) = .ok x := rfl

/-- The success value of the executable raw-angle reader has exactly this residue. -/
private theorem angle_read {e : Expr} {n : Nat} (h : RawExecution.angle e = .ok n) :
    ∃ v : Eighths e, (v.count % 8).toNat = n := by
  cases he : eighths e with
  | none => simp [RawExecution.angle, RawExecution.required, he, bind, Except.bind] at h
  | some v =>
    exact ⟨v, by simpa [RawExecution.angle, RawExecution.required, he, bind, Except.bind] using h⟩

private theorem residue_lt (k : ℤ) : (k % 8).toNat < 8 := by omega

private def half (n : Nat) (h : n < 8) : Fin 4 := ⟨n/2, by omega⟩

private theorem even_angle (k : ℤ) {n : Nat} (h : (k % 8).toNat = n) (even : n % 2 = 0) :
    canonical k = ((n/2 : ℕ) : ℝ)*Real.pi/2 := by
  have hn : ((n : ℝ) : ℝ) = 2 * ((n/2 : ℕ) : ℝ) := by exact_mod_cast (show n = 2*(n/2) by omega)
  rw [canonical,h,hn]; ring

/-- The matrix referred to here is taken from the same local column interpreter as
the certified circuit. The statement also binds the packet's actual global operands. -/
def Models (l : RawExecution.Layout) (m : Nat) (raw : Pulse.Instruction)
    (out : List NativeBranch.Op) : Prop :=
  match raw with
  | .r ion theta phi => ∃ (q : Nat) (code : List NativeBranch.Op), l.operand m ion = .ok q ∧
    out = code.map (fun o ↦ {o with q := q}) ∧
    ∀ env, ∃ z : ℂ, z ≠ 0 ∧ R (theta.denote env) (phi.denote env) = z • encodedUnary code
  | .ms c t theta => ∃ (q r : Nat) (k : Fin 4), l.operand m c = .ok q ∧ l.operand m t = .ok r ∧
    out = [RawExecution.operation "MS" q r k.val] ∧
    ∀ env, ∃ z : ℂ, z ≠ 0 ∧ MS (theta.denote env) = z • encodedMS k

/-- Every raw pulse admitted by the executable decoder agrees with QCCDCert's analytic R
or MS, on its actual operands, up to one input-independent nonzero scalar. -/
theorem pulse_sound {l m raw out} (ok : RawExecution.pulse l m raw = .ok out) :
    Models l m raw out := by
  cases raw with
  | ms c t theta =>
    cases ha : RawExecution.angle theta with
    | error e => simp [RawExecution.pulse, ha, bind, Except.bind] at ok
    | ok n =>
      obtain ⟨v,hv⟩ := angle_read ha
      let k := half n (hv ▸ residue_lt v.count)
      by_cases legal : c != t && n % 2 == 0
      · cases hc : l.operand m c <;> cases ht : l.operand m t <;>
          simp [RawExecution.pulse,ha,legal,hc,ht,bind,Except.bind] at ok
        rename_i q r
        refine ⟨q,r,k,hc,ht,ok.symm,?_⟩
        intro env
        refine ⟨sign v.count * scale k, mul_ne_zero (sign_ne_zero _) (scale_ne_zero _), ?_⟩
        rw [raw_MS_canonical v, even_angle _ hv (by simpa using (Bool.and_eq_true_iff.mp legal).2),
          ← smul_smul]
        exact congrArg (sign v.count • ·) (MS_quarter k)
      · simp [RawExecution.pulse,ha,legal,bind,Except.bind] at ok
  | r ion theta phi =>
    cases hq : l.operand m ion with
    | error e => simp [RawExecution.pulse,hq,bind,Except.bind] at ok
    | ok q =>
      cases ht : RawExecution.angle theta <;> cases hp : RawExecution.angle phi <;>
        simp [RawExecution.pulse,hq,ht,hp,bind,Except.bind] at ok
      rename_i t p
      obtain ⟨tv,th⟩ := angle_read ht
      obtain ⟨pv,ph⟩ := angle_read hp
      let k := half t (th ▸ residue_lt tv.count)
      let a := half p (ph ▸ residue_lt pv.count)
      by_cases et : t % 2 = 0
      · by_cases ep : p % 2 = 0
        · simp [et,ep] at ok
          refine ⟨q,rotation k a,hq,ok.symm,?_⟩
          intro env
          refine ⟨sign tv.count * scale k, mul_ne_zero (sign_ne_zero _) (scale_ne_zero _), ?_⟩
          rw [raw_R_canonical tv pv, even_angle _ th et, even_angle _ ph ep, ← smul_smul]
          exact congrArg (sign tv.count • ·) (R_quarter k a)
        · by_cases four : t = 4
          · simp [ep,four] at ok
            have phase : (p % 4 = 1) ↔ a.val % 2 = 0 := by dsimp [a,half]; omega
            refine ⟨q,diagonal a,hq,?_,?_⟩
            · simpa [diagonal,phase,RawExecution.operation] using ok.symm
            intro env
            refine ⟨sign tv.count * diagonalScale a,
              mul_ne_zero (sign_ne_zero _) (diagonalScale_ne_zero _), ?_⟩
            have axisEq : canonical pv.count = oddAxis a := by
              unfold canonical oddAxis
              rw [ph, show 2*a.val+1 = p by dsimp [a,half]; omega]
            rw [raw_R_canonical tv pv, axisEq, ← smul_smul]
            have he : canonical tv.count = Real.pi := by rw [canonical,th,four]; norm_num
            rw [he,R_diagonal]
          · simp [et,ep,four] at ok
      · simp [show t % 2 = 1 by omega] at ok

end QCCD.Distributed.RawPulseSemantics

open Lean QCCD.Distributed.RawExecution in
#eval show IO Unit from do
  if let some path ← IO.getEnv "QCCD_RAW_INPUT" then
    match (Json.parse (← IO.FS.readFile path)).bind verifyFile with
    | .ok result => IO.println (result.setObjVal! "pulseTheorem"
        (toJson "QCCD.Distributed.RawPulseSemantics.pulse_sound")).compress
    | .error err => throw (IO.userError err)
