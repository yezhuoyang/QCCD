import NetworkCoordinates
import NetworkFactory

/-! The shared-register actions of timestamped native pulses and network events. -/
namespace QCCD.Distributed.NetworkSemantics

open Lean QCCD.Dynamic QCCD.OpenQASM QCCD.Native.Quantum NetworkCoordinates

inductive Interaction where
  | pair (job a b : Nat) (negative : Bool)
  | observe (job detector message : Nat) (value : Bool)
  | deliver (job message : Nat) (value : Bool)
  | release (job ion : Nat)
  deriving DecidableEq, ToJson

/-- Conditional on the factory herald, create the signed Psi pair on clean work ions.
Copy each selected detector outcome before its slot can be reused. -/
noncomputable def interact (n : Nat) : Interaction → Quantum.State n → Quantum.State n
  | .pair _ a b neg, s => NetworkFactory.prepare n a b neg s
  | .observe _ bit msg v, s => (s.filter fun x ↦ x.classical bit == v).map
      fun x ↦ {x with classical := Function.update x.classical msg (x.classical bit)}
  | .deliver _ msg v, s => s.filter fun x ↦ x.classical msg == v
  | .release .., s => s

inductive Atom where
  | pulse (p : PulseInstruction)
  | network (e : Interaction)
  deriving DecidableEq

inductive Native (n : Nat) where
  | pulse (m : Coordinates n) (p : PulseInstruction) (valid : scalarValid m.ions m.bits p)
  | network (e : Interaction)

def Native.atom {n} : Native n → Atom
  | .pulse m p _ => .pulse (rename m.ions m.bits p)
  | .network e => .network e

noncomputable def Native.act {n} (extra : Nat) (env : String → ℝ) :
    Quantum.State (n+extra) → Native n → Quantum.State (n+extra)
  | s, .pulse m p _ => Quantum.lift (physicalBranch m extra env p) s
  | s, .network e => interact _ e s

noncomputable def Atom.act (n : Nat) (env : String → ℝ) : Quantum.State n → Atom → Quantum.State n
  | s, .pulse p => interpretPulseInstruction n env p s
  | s, .network e => interact n e s

theorem native_atom {n} (extra : Nat) (env : String → ℝ) (i : Native n) (s : Quantum.State (n+extra)) :
    Native.act extra env s i = Atom.act _ env s i.atom := by
  cases i with
  | network => rfl
  | pulse m p valid =>
    exact congrArg (fun f ↦ Quantum.lift f s) (funext (branch_refines m extra env p valid))

end QCCD.Distributed.NetworkSemantics
