import RegisterSlice
import QCCD.Dynamic.Semantics

/-! Semantics of a calibrated endpoint's scalar effects on a shared quantum register. -/
namespace QCCD.Distributed.NetworkCoordinates

open QCCD.Dynamic QCCD.Native.Quantum QCCD.OpenQASM

structure Coordinates (n : Nat) where
  ions : List Nat
  bits : List Nat
  distinct : ions.Nodup
  bounded : ∀ x ∈ ions, x < n

def addr (xs : List Nat) (i : Nat) := xs[i]?.getD 0

def Coordinates.embedding {n} (m : Coordinates n) (extra : Nat) : Fin m.ions.length ↪ Fin (n + extra) where
  toFun i := ⟨m.ions.get i, by have := m.bounded _ (List.get_mem m.ions i); omega⟩
  inj' _ _ h := m.distinct.injective_get (congrArg Fin.val h)

private theorem named {n} (m : Coordinates n) (extra i : Nat) (h : i < m.ions.length) :
    addr m.ions i = (m.embedding extra ⟨i,h⟩).val := by simp [addr, Coordinates.embedding, h]

def renamePulse (q : Nat → Nat) : Pulse.Instruction → Pulse.Instruction
  | .r i θ φ => .r (q i) θ φ
  | .ms c t θ => .ms (q c) (q t) θ

def rename (qs bs : List Nat) : PulseInstruction → PulseInstruction
  | .pulse p g => .pulse {p with pulse := renamePulse (addr qs) p.pulse} g
  | .measure o i b g => .measure o (addr qs i) (addr bs b) g
  | .reset o i g => .reset o (addr qs i) g
  | .barrier b g => .barrier {b with operands := b.operands.map (addr qs)} g
  | .latch o bits v => .latch o (bits.map (addr bs)) v

def scalarValid (qs bs : List Nat) : PulseInstruction → Bool
  | .pulse ⟨_,.r i ..⟩ false => i < qs.length
  | .pulse ⟨_,.ms c t _⟩ false => c < qs.length && t < qs.length && c != t
  | .measure _ i b false => i < qs.length && b < bs.length
  | .reset _ i false => i < qs.length
  | .barrier .. => true
  | _ => false

theorem pulse_lift {n} (m : Coordinates n) (extra : Nat) (env : String → ℝ)
    (p : Pulse.LocatedPulse) (ok : scalarValid m.ions m.bits (.pulse p false)) :
    RegisterSlice.lift (m.embedding extra) (p.pulse.operator m.ions.length env) =
      (renamePulse (addr m.ions) p.pulse).operator (n+extra) env := by
  rcases p with ⟨o,p⟩
  cases p with
  | r i θ φ =>
    have hi : i < m.ions.length := by simpa [scalarValid] using ok
    simp [renamePulse, Pulse.Instruction.operator, hi, named m extra i hi, RegisterSlice.lift_embed1]
  | ms c t θ =>
    obtain ⟨⟨hc,ht⟩,hne⟩ : (c < m.ions.length ∧ t < m.ions.length) ∧ c ≠ t := by
      simpa [scalarValid] using ok
    have ne : (m.embedding extra ⟨c,hc⟩).val ≠ (m.embedding extra ⟨t,ht⟩).val :=
      fun h ↦ hne (congrArg Fin.val ((m.embedding extra).injective (Fin.ext h)))
    simp [renamePulse, Pulse.Instruction.operator, hc, ht, hne, named m extra c hc,
      named m extra t ht, ne, RegisterSlice.lift_embed2]

theorem measurement_lift {n} (m : Coordinates n) (extra i : Nat) (h : i < m.ions.length) (v : Bool) :
    RegisterSlice.lift (m.embedding extra) (Quantum.measurementOperator m.ions.length i v) =
      Quantum.measurementOperator (n+extra) (addr m.ions i) v := by
  simp [Quantum.measurementOperator, h, named m extra i h, RegisterSlice.lift_embed1]

theorem reset_lift {n} (m : Coordinates n) (extra i : Nat) (h : i < m.ions.length) (v : Bool) :
    RegisterSlice.lift (m.embedding extra) (Quantum.resetOperator m.ions.length i v) =
      Quantum.resetOperator (n+extra) (addr m.ions i) v := by
  simp [Quantum.resetOperator, h, named m extra i h, RegisterSlice.lift_embed1]

/-- Apply local operators, tensored with identity on all other ions, to the actual joint state.
Detector outcomes share a globally addressed classical store. -/
noncomputable def physicalBranch {n} (m : Coordinates n) (extra : Nat) (env : String → ℝ)
    (p : PulseInstruction) (s : Quantum.Branch (n+extra)) : Quantum.State (n+extra) :=
  let lift := RegisterSlice.lift (m.embedding extra)
  match p with
  | .pulse op _ => [Quantum.unitaryBranch (lift (op.pulse.operator m.ions.length env)) s]
  | .measure _ i b _ => [false,true].map fun v ↦
    {s with classical := Function.update s.classical (addr m.bits b) v,
            quantum := densityAction (lift (Quantum.measurementOperator m.ions.length i v)) s.quantum}
  | .reset _ i _ =>
    let term v := densityAction (lift (Quantum.resetOperator m.ions.length i v)) s.quantum
    [{s with quantum := term false + term true}]
  | _ => [s]

theorem branch_refines {n} (m : Coordinates n) (extra : Nat) (env : String → ℝ)
    (p : PulseInstruction) (ok : scalarValid m.ions m.bits p) (s : Quantum.Branch (n+extra)) :
    physicalBranch m extra env p s = pulseBranch (n+extra) env (rename m.ions m.bits p) s := by
  cases p with
  | pulse op g =>
    cases g
    · simp [physicalBranch, rename, pulseBranch, applyGuard, pulse_lift m extra env op ok]
    · simp [scalarValid] at ok
  | measure o i b g =>
    cases g
    · have hi : i < m.ions.length := (by simpa [scalarValid] using ok : i < m.ions.length ∧ b < m.bits.length).1
      simp [physicalBranch, rename, pulseBranch, applyGuard, Quantum.measureBranch,
        Quantum.measureOutcome, measurement_lift m extra i hi]
    · simp [scalarValid] at ok
  | reset o i g =>
    cases g
    · have hi : i < m.ions.length := by simpa [scalarValid] using ok
      simp [physicalBranch, rename, pulseBranch, applyGuard, Quantum.resetBranch,
        Quantum.resetChannel, reset_lift m extra i hi]
    · simp [scalarValid] at ok
  | barrier => rfl
  | latch => simp [scalarValid] at ok

end QCCD.Distributed.NetworkCoordinates
