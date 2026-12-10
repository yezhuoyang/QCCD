import EndpointSemantics

/-! Bounds on exact source covers whose physical ion placements match at every join. -/
namespace QCCD.Distributed.PlacementCover

open QCCD.OpenQASM

abbrev Position := List (List Nat)

structure Entry where
  key : Nat
  gates : List Normalized.Gate
  price : Nat
  entry : Position
  exits : List Position
  deriving DecidableEq

def joins : Option Entry → Entry → Bool
  | none, _ => true
  | some prev, next => prev.exits.all (· == next.entry)

theorem join_sound {a b : Entry} (h : joins (some a) b = true)
    (p : Position) (hp : p ∈ a.exits) : p = b.entry := by
  exact beq_iff_eq.mp (List.all_eq_true.mp h p hp)

def legal (prev : Option Entry) : List Entry → Bool
  | [] => true
  | x :: xs => joins prev x && legal (some x) xs

def gates (xs : List Entry) := xs.flatMap Entry.gates
def cost (xs : List Entry) := (xs.map Entry.price).sum

abbrev BoundsTable := List (List Nat)

def value (rows : BoundsTable) (prev : Option Entry) (i : Nat) : Nat :=
  ((rows[(prev.map (fun e ↦ e.key + 1)).getD 0]?).getD [])[i]?.getD 0

def states (lib : List Entry) := none :: lib.map some

def Bounds (src : List Normalized.Gate) (lib : List Entry) (rows : BoundsTable) : Prop :=
  ∀ prev ∈ states lib, value rows prev src.length = 0 ∧
    ∀ i ∈ List.range (src.length+1), ∀ b ∈ lib,
      joins prev b = true → (src.drop i).take b.gates.length = b.gates →
      value rows prev i ≤ b.price + value rows (some b) (i+b.gates.length)

instance (src lib rows) : Decidable (Bounds src lib rows) := by unfold Bounds; infer_instance

private theorem lower {src lib rows} (cert : Bounds src lib rows) (xs : List Entry)
    (members : ∀ x ∈ xs, x ∈ lib) (prev : Option Entry) (known : prev ∈ states lib)
    (placed : legal prev xs = true) (pre : List Normalized.Gate) (fit : src = pre ++ gates xs) :
    value rows prev pre.length ≤ cost xs := by
  induction xs generalizing pre prev with
  | nil =>
    simp [gates] at fit
    simpa [fit,cost] using (cert prev known).1.le
  | cons b bs ih =>
    have fits : src = pre ++ (b.gates ++ gates bs) := fit
    obtain ⟨ok, tail⟩ := Bool.and_eq_true_iff.mp placed
    have member := members b List.mem_cons_self
    have edge := (cert prev known).2 pre.length (by simp [fits]) b member ok (by simp [fits])
    have bound := ih (fun x hx ↦ members x (List.mem_cons_of_mem b hx)) (some b)
      (by simp [states,member]) tail (pre ++ b.gates) (by simpa [List.append_assoc] using fits)
    exact edge.trans (Nat.add_le_add_left (by simpa using bound) _)

/-- A tight feasible cover minimizes the cost over every physically composable exact cover. -/
theorem optimal_cover {src lib rows} (cert : Bounds src lib rows) (chosen other : List Entry)
    (tight : cost chosen = value rows none 0) (members : ∀ b ∈ other, b ∈ lib)
    (placed : legal none other = true) (fit : gates other = src) : cost chosen ≤ cost other := by
  rw [tight]
  exact lower cert other members none (by simp [states]) placed [] (by simpa using fit.symm)

end QCCD.Distributed.PlacementCover
