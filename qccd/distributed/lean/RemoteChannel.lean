import RemoteTransfer

/-! From QCCDCert's analytic source gates and recycled Bell slots to the source CNOT. -/
namespace QCCD.Distributed.RemoteChannel

open QCCD.Native.Quantum QCCD.Dynamic QCCD.OpenQASM
open NetworkReadout NetworkProtocol RemoteTransfer

inductive Gate where
  | x (q : Fin 4)
  | z (q : Fin 4)
  | h (q : Fin 4)
  | cx (c t : Fin 4) (distinct : c ≠ t)
  | read (q : Fin 4) (v : Bool)
  | pump (q : Fin 4) (v : Bool)
  | pair (s : Bool)

def Gate.op : Gate → Op
  | .x q => .one q zx
  | .z q => .one q zz
  | .h q => .one q zh
  | .cx c t _ => .two c t zcx
  | .read q v => .one q (zm v)
  | .pump q v => .one q (zr v)
  | .pair s => .two 2 3 (zbell s)

noncomputable def Gate.gain : Gate → ℂ
  | .h _ | .pair _ => FactoryProjection.normAmp
  | _ => 1

def Gate.instruction {n} (f : Fin 4 ↪ Fin n) : Gate → NetworkProtocol.Instruction
  | .x q => .gate (xgate (f q).val)
  | .z q => .gate (zgate (f q).val)
  | .h q => .gate (hgate (f q).val)
  | .cx c t _ => .gate (.cx (f c).val (f t).val)
  | .read q v => .effect (.read (f q).val v)
  | .pump q v => .effect (.pump (f q).val v)
  | .pair s => .effect (.pair (f 2).val (f 3).val s)

private theorem x_matrix : u3 Real.pi 0 Real.pi = zx.map (Int.cast : ℤ → ℂ) := by
  ext i j; fin_cases i <;> fin_cases j <;> norm_num [u3, zx, Complex.exp_pi_mul_I]

private theorem z_matrix : u3 0 0 Real.pi = zz.map (Int.cast : ℤ → ℂ) := by
  ext i j; fin_cases i <;> fin_cases j <;> simp [u3, zz, Complex.exp_pi_mul_I, Matrix.map_apply]

private theorem h_matrix : u3 (Real.pi/2) 0 Real.pi =
    (FactoryProjection.normAmp : ℂ) • zh.map (Int.cast : ℤ → ℂ) := by
  have half : Real.pi / 2 / 2 = Real.pi / 4 := by ring
  ext i j; fin_cases i <;> fin_cases j <;>
    norm_num [u3, zh, FactoryProjection.normAmp, half, Real.sin_pi_div_four, Real.cos_pi_div_four,
      Complex.exp_pi_mul_I]

private theorem cx_matrix : CX = zcx.map (Int.cast : ℤ → ℂ) := by
  ext i j; fin_cases i <;> fin_cases j <;> norm_num [CX, zcx]

private theorem projector_matrix (v : Bool) : Quantum.projector v = (zm v).map (Int.cast : ℤ → ℂ) := by
  cases v <;> ext i j <;> fin_cases i <;> fin_cases j <;> norm_num [Quantum.projector, zm]

private theorem pump_matrix (v : Bool) : Quantum.resetKraus v = (zr v).map (Int.cast : ℤ → ℂ) := by
  cases v <;> ext i j <;> fin_cases i <;> fin_cases j <;> norm_num [Quantum.resetKraus, zr]

private theorem insertion_matrix (s : Bool) : NetworkFactory.insertion s =
    (FactoryProjection.normAmp : ℂ) • (zbell s).map (Int.cast : ℤ → ℂ) := by
  have signs : ∀ (sg a b : Bool),
      (NativeBranch.column 2 0 (FactoryProjection.bellCode sg))[a.toNat + 2*b.toNat]! =
      (if a == b then (0,0) else if sg && a then (-1,0) else (1,0)) := by decide +kernel
  have amplitude (a b : Bool) :
      FactoryProjection.bell s (a,b) = (if a == b then 0 else if s && a then -1 else 1) := by
    let cast := fun p : NativeBranch.Amp ↦ (⟨p.1,p.2⟩ : ℂ)
    change cast ((NativeBranch.column 2 0 (FactoryProjection.bellCode s))[a.toNat + 2*b.toNat]!) = _
    rw [signs]
    cases s <;> cases a <;> cases b <;> norm_num [cast, Complex.ext_iff]
  ext i j
  fin_cases i <;> fin_cases j <;> cases s <;>
    simp [NetworkFactory.insertion,NetworkFactory.bits, amplitude, zbell, hiBit, loBit]

private theorem distinct_val {n} (f : Fin 4 ↪ Fin n) {a b : Fin 4} (h : a ≠ b) :
    (f a).val ≠ (f b).val := fun eq ↦ h (f.injective (Fin.ext eq))

theorem analytic {n} (f : Fin 4 ↪ Fin n) (env : String → ℝ) (g : Gate) (ρ : Reg n) :
    (g.instruction f).act n env ρ = densityAction (g.gain • g.op.embedded f) ρ := by
  cases g with
  | x q | z q | h q =>
    simp [Gate.instruction, NetworkProtocol.Instruction.act, xgate, zgate, hgate,
      Normalized.Gate.operator, Expr.denote, Pulse.halfPi, registerQasmU_density,
      x_matrix, z_matrix, h_matrix, Gate.gain, Gate.op, Op.embedded, embed1_smul]
  | cx c t ne =>
    simp [Gate.instruction, NetworkProtocol.Instruction.act, Normalized.Gate.operator, registerCX,
      distinct_val f ne, Gate.op, Gate.gain, Op.embedded, cx_matrix]
  | read q v | pump q v =>
    simp [Gate.instruction, NetworkProtocol.Instruction.act, Low.act, Low.operator,
      Quantum.measurementOperator, Quantum.resetOperator, Gate.gain, Gate.op, Op.embedded,
      projector_matrix, pump_matrix]
  | pair s =>
    simp [Gate.instruction, NetworkProtocol.Instruction.act, Low.act, Low.operator,
      NetworkReadout.Step.operator, distinct_val f (by decide : (2 : Fin 4) ≠ 3),
      Gate.op, Gate.gain, Op.embedded, insertion_matrix, embed2_smul]

def gates (s a b : Bool) : List Gate :=
  [.pair s,.x 3] ++ (if s then [.z 2] else []) ++
  [.cx 0 2 (by decide),.read 2 a,.pump 2 a] ++ (if a then [.x 3] else []) ++
  [.cx 3 1 (by decide),.h 3,.read 3 b,.pump 3 b] ++ (if b then [.z 0] else [])

private theorem execute_gates {n} (f : Fin 4 ↪ Fin n) (env : String → ℝ)
    (gs : List Gate) (ρ : Reg n) :
    TimeOrder.execute (NetworkProtocol.Instruction.act n env) (gs.map (Gate.instruction f)) ρ =
      densityAction ((gs.map Gate.gain).prod • embeddedProduct f (gs.map Gate.op)) ρ := by
  induction gs generalizing ρ with
  | nil => simp [TimeOrder.execute, embeddedProduct, densityAction]
  | cons g gs ih =>
    change TimeOrder.execute _ (gs.map _) ((g.instruction f).act n env ρ) = _
    rw [analytic, ih, densityAction_comp]
    simp [embeddedProduct, smul_smul, mul_comm]

private theorem gain (s a b : Bool) : ((gates s a b).map Gate.gain).prod = 1/2 := by
  have sq : FactoryProjection.normAmp * FactoryProjection.normAmp = 1/2 := by
    unfold FactoryProjection.normAmp
    nlinarith [Real.sq_sqrt (by norm_num : (0 : ℝ) ≤ 2)]
  cases s <;> cases a <;> cases b <;> simp [gates,Gate.gain, ← Complex.ofReal_mul,sq]

private theorem shape {n} (f : Fin 4 ↪ Fin n) (s a b : Bool) : (Call.remote (f 0).val (f 1).val (f 2).val (f 3).val s a b).protocol =
      (gates s a b).map (Gate.instruction f) := by cases s <;> cases a <;> cases b <;> rfl
private theorem ops (s a b : Bool) : (gates s a b).map Gate.op = code s a b := by cases s <;> cases a <;> cases b <;> rfl

private theorem half_action {n} (A ρ : Reg n) :
    densityAction ((1/2 : ℂ) • A) ρ = (1/4 : ℂ) • densityAction A ρ := by
  simp only [densityAction, Matrix.conjTranspose_smul, Matrix.smul_mul, Matrix.mul_smul, smul_smul]
  congr 1
  norm_num

private theorem target_action {n} (f : Fin 4 ↪ Fin n) (env : String → ℝ) (ρ : Reg n)
    (first : Fixed (f 2).val false ρ) (second : Fixed (f 3).val false ρ) :
    densityAction (embeddedProduct f target) ρ =
      densityAction ((Normalized.Gate.cx (f 0).val (f 1).val).operator n env) ρ := by
  unfold Fixed at first second
  simp only [Quantum.measurementOperator, Fin.is_lt, dif_pos, projector_matrix] at first second
  simp only [target, embeddedProduct, one_mul, Op.embedded, ← densityAction_comp, first, second]
  simp [Normalized.Gate.operator, registerCX, distinct_val f (by decide : (0 : Fin 4) ≠ 1), cx_matrix]

/-- The whole recorded remote call, including both independent reset channels, has
weight one quarter and returns both work ions clean on every input with clean slots. -/
theorem remote_correct {n} (f : Fin 4 ↪ Fin n) (env : String → ℝ) (s a b : Bool)
    (checked : correct s a b = true) (ρ : Reg n)
    (first : Fixed (f 2).val false ρ) (second : Fixed (f 3).val false ρ) :
    TimeOrder.execute (NetworkProtocol.Instruction.act n env)
      ((Call.remote (f 0).val (f 1).val (f 2).val (f 3).val s a b).protocol) ρ =
    (1/4 : ℂ) • densityAction ((Normalized.Gate.cx (f 0).val (f 1).val).operator n env) ρ := by
  have eq := execute_gates f env (gates s a b) ρ
  rw [← shape f s a b, gain s a b, ops s a b, transfer f checked] at eq
  exact eq.trans ((half_action _ _).trans (congrArg ((1/4 : ℂ) • ·) (target_action f env ρ first second)))

end QCCD.Distributed.RemoteChannel
