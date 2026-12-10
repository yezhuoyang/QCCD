import SymbolicClock
import Mathlib.Algebra.Order.BigOperators.Group.Finset
namespace QCCD.Distributed.SequenceBudget
open SymbolicClock RetryClock Dynamic.Parallel
private theorem path_mono (xs : List Nat) {a b : Nat → Nat} (le : ∀ j, a j ≤ b j) :
    (xs.map a).sum ≤ (xs.map b).sum := by
  induction xs with
  | nil => exact le_rfl
  | cons j js ih => simpa using Nat.add_le_add (le j) ih
theorem time_mono (x : Time) {a b : Nat → Nat} (le : ∀ j, a j ≤ b j) :
    x.eval a ≤ x.eval b := by
  induction x with
  | path t => exact Nat.add_le_add_left (path_mono t.jobs le) _
  | join u v hu hv => exact max_le_max hu hv
/-- The last completion tick reported by QCCDCert, including ion returns. -/
def physical {R : Type} [DecidableEq R] (code : List (Command R)) (d : Nat → Nat) :=
  (final ⟨[],0,0⟩ (code.map (timed d))).horizon

private def endTime {R : Type} [DecidableEq R] (a : Calendar R) : List (Command R) → Time
  | [] => a.horizon
  | c :: cs => endTime (tick a c).2 cs

private theorem endTime_exact {R : Type} [DecidableEq R] {a : Calendar R} {s : State R}
    {d : Nat → Nat} (agrees : Agrees d a s) (cs : List (Command R)) :
    (endTime a cs).eval d = (final s (cs.map (timed d))).horizon := by
  induction cs generalizing a s with
  | nil => exact agrees.2.2
  | cons c cs ih => exact ih (tick_eval agrees c).2

theorem completion_mono {R : Type} [DecidableEq R] (code : List (Command R))
    {a b : Nat → Nat} (le : ∀ j, a j ≤ b j) : physical code a ≤ physical code b := by
  have eq (d : Nat → Nat) : (endTime ⟨fun _ ↦ zero,zero,zero⟩ code).eval d = physical code d :=
    endTime_exact (s := ⟨[],0,0⟩) (by simp [Agrees,zero,Time.eval,Term.eval,Dynamic.Parallel.get]) code
  rw [← eq, ← eq]
  exact time_mono _ le

/-- A signed native program with an independently bounded service clock for each Bell request. -/
structure Arm (R : Type) [DecidableEq R] where
  code : List (Command R)
  high : Nat → Nat
  ticks : Nat
  priced : ticks = physical code high

variable {R : Type} [DecidableEq R]

def peak : List (Arm R) → Nat
  | [] => 0
  | a :: arms => max a.ticks (peak arms)

def Feasible (arms : List (Arm R)) (t : Nat) : Prop :=
  ∃ a ∈ arms, ∃ d : Nat → Nat, (∀ j, d j ≤ a.high j) ∧ physical a.code d = t

private theorem member_le {a : Arm R} {arms} (h : a ∈ arms) : a.ticks ≤ peak arms := by
  induction arms with
  | nil => simp at h
  | cons b bs ih =>
    rcases List.mem_cons.mp h with rfl | h
    · exact Nat.le_max_left ..
    · exact (ih h).trans (Nat.le_max_right ..)

theorem feasible_le {arms : List (Arm R)} {t} (h : Feasible arms t) : t ≤ peak arms := by
  obtain ⟨a, member, d, le, rfl⟩ := h
  exact (completion_mono a.code le).trans (a.priced ▸ member_le member)

private theorem peak_member (arms : List (Arm R)) (ne : arms ≠ []) :
    ∃ a ∈ arms, a.ticks = peak arms := by
  induction arms with
  | nil => contradiction
  | cons b bs ih =>
    by_cases h : peak bs ≤ b.ticks
    · exact ⟨b, List.mem_cons_self, (max_eq_left h).symm⟩
    · have n : bs ≠ [] := by rintro rfl; simp [peak] at h
      obtain ⟨a, m, eq⟩ := ih n
      exact ⟨a, List.mem_cons_of_mem b m, eq.trans (max_eq_right (by omega)).symm⟩

/-- Native blocks return their work ions before the next block starts. -/
inductive Runtime : List (List (Arm R)) → Nat → Prop
  | nil : Runtime [] 0
  | cons {a bs t u} : Feasible a t → Runtime bs u → Runtime (a::bs) (t+u)

theorem runtime_le {bs : List (List (Arm R))} {t} (h : Runtime bs t) : t ≤ (bs.map peak).sum := by
  induction h with
  | nil => exact le_rfl
  | cons ha _ ih => exact Nat.add_le_add (feasible_le ha) ih

theorem attain (bs : List (List (Arm R))) (ne : ∀ a ∈ bs, a ≠ []) :
    Runtime bs (bs.map peak).sum := by
  induction bs with
  | nil => exact .nil
  | cons arms bs ih =>
    obtain ⟨a,m,eq⟩ := peak_member arms (ne _ List.mem_cons_self)
    exact .cons ⟨a,m,a.high,fun _ ↦ le_rfl,a.priced.symm.trans eq⟩
      (ih (fun b h ↦ ne b (List.mem_cons_of_mem arms h)))

end QCCD.Distributed.SequenceBudget
