import Mathlib.Logic.Equiv.Fintype
import Mathlib.Data.Fintype.BigOperators
import QCCD.OpenQASM.Syntax

namespace QCCD.Distributed.IdleRegister

/-- A choice of distinct resident traps for every gate operand extends to the full
source register exactly when there are enough resident traps for all wires. -/
theorem extend_iff {Wire Seat : Type*} [Fintype Wire] [Fintype Seat]
    (active : Set Wire) (installed : active ↪ Seat) :
    (∃ full : Wire ↪ Seat, ∀ w : active, full w.val = installed w) ↔
      Fintype.card Wire ≤ Fintype.card Seat := by
  classical
  constructor
  · rintro ⟨full, _⟩
    exact Fintype.card_le_of_embedding full
  · intro room
    obtain ⟨base⟩ := Function.Embedding.nonempty_of_card_le room
    let occupied : active ↪ Seat := (Function.Embedding.subtype active).trans base
    let exchange := occupied.toEquivRange.symm.trans installed.toEquivRange
    refine ⟨base.trans exchange.extendSubtype.toEmbedding, ?_⟩
    intro w
    change exchange.extendSubtype (occupied w) = installed w
    rw [exchange.extendSubtype_apply_of_mem _ (Set.mem_range_self w)]
    change installed (occupied.toEquivRange.symm ⟨occupied w, _⟩) = installed w
    simp

/-- Any placement constraint on the gate operands (including reachability and
co-location) survives installing the remaining, unreferenced source wires. -/
theorem placement_iff {Wire Seat : Type*} [Fintype Wire] [Fintype Seat]
    (active : Set Wire) (valid : (active → Seat) → Prop) :
    (∃ full : Wire ↪ Seat, valid (fun w => full w.val)) ↔
      Fintype.card Wire ≤ Fintype.card Seat ∧ ∃ part : active ↪ Seat, valid part := by
  constructor
  · rintro ⟨full, works⟩
    exact ⟨Fintype.card_le_of_embedding full, (Function.Embedding.subtype active).trans full, works⟩
  · rintro ⟨room, part, works⟩
    obtain ⟨full, agrees⟩ := (extend_iff active part).2 room
    exact ⟨full, by rwa [funext agrees]⟩

/-- The source wires needed by QCCDCert's normalized U/CX gate stream. -/
def gateOperands (width : Nat) (gates : List OpenQASM.Normalized.Gate) : Set (Fin width) :=
  fun w => ∃ g ∈ gates, match g with
    | .u _ _ _ target => w.val = target
    | .cx control target => w.val = control ∨ w.val = target

/-- A trap is scoped to its QCCD. After reserving ports and enumerating legal
resident traps, a placement may require any joint predicate on its operands. -/
theorem native_traps_iff {Module : Type*} [Fintype Module] (traps : Module → Nat)
    (width : Nat) (gates : List OpenQASM.Normalized.Gate)
    (valid : (gateOperands width gates → (m : Module) × Fin (traps m)) → Prop) :
    (∃ full : Fin width ↪ ((m : Module) × Fin (traps m)), valid (fun q => full q.val)) ↔
      width ≤ ∑ m, traps m ∧
        ∃ part : gateOperands width gates ↪ ((m : Module) × Fin (traps m)), valid part := by
  classical
  simpa using placement_iff (gateOperands width gates) valid

end QCCD.Distributed.IdleRegister
