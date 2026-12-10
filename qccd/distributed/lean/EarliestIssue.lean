import RetrySchedule
import Mathlib.Data.List.Forall2

/-! Earliest feasible starts for a fixed ordering of QCCDCert resource conflicts. -/
namespace QCCD.Distributed.RetryClock

open QCCD.Dynamic.Parallel

variable {R : Type} [DecidableEq R]

private def Available (s : State R) (e : Event R) (t : Nat) : Prop :=
  s.floor ≤ t ∧ (∀ r ∈ e.resources, Dynamic.Parallel.get s.avail r ≤ t) ∧ (e.global = true → s.horizon ≤ t)

private theorem ready_le (s : State R) (rs : List R) (t : Nat) (hf : s.floor ≤ t)
    (h : ∀ r ∈ rs, Dynamic.Parallel.get s.avail r ≤ t) : ready s rs ≤ t := by
  induction rs with
  | nil => exact hf
  | cons r tail ih =>
    exact Nat.max_le.mpr ⟨h _ List.mem_cons_self, ih (fun q hq ↦ h q (List.mem_cons_of_mem _ hq))⟩

private theorem step_le {s : State R} {e : Event R} {t : Nat} (h : Available s e t) :
    (step s e).1 ≤ t := by
  by_cases g : e.global = true
  · simpa [step,g] using h.2.2 g
  · simpa [step,g] using ready_le s _ t h.1 h.2.1

private theorem available_after {s : State R} {e f : Event R} {t u : Nat}
    (ok : Available s e t) (later : Available s f u)
    (order : Conflict e f → t + e.duration ≤ u) : Available (step s e).2 f u := by
  have early := step_le ok
  by_cases g : e.global = true
  · have ends : s.horizon + e.duration ≤ u := by
      have := order (Or.inl g)
      simp [step,g] at early
      omega
    exact (by simpa [Available,step,g] using And.intro ends (And.intro later.2.1 (fun _ ↦ ends)))
  · have finish (conf : Conflict e f) : ready s e.resources + e.duration ≤ u := by
      have := order conf
      simp [step,g] at early
      omega
    refine ⟨by simpa [step,g] using later.1, ?_, ?_⟩
    · intro r hr
      by_cases h : r ∈ e.resources
      · simpa [step,g,get_occupy,h] using finish (.inr (.inr ⟨r,h,hr⟩))
      · simpa [step,g,get_occupy,h] using later.2.1 r hr
    · intro fg
      simpa [step,g] using Nat.max_le.mpr ⟨later.2.2 fg, finish (.inr (.inl fg))⟩

private theorem earliest_from (s : State R) (proposed : List (Event R × Nat))
    (ordered : proposed.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2))
    (available : ∀ p ∈ proposed, Available s p.1 p.2) :
    List.Forall₂ (· ≤ ·) ((run s (proposed.map Prod.fst)).map Prod.snd) (proposed.map Prod.snd) := by
  induction proposed generalizing s with
  | nil => exact .nil
  | cons p ps ih =>
    obtain ⟨first,rest⟩ := List.pairwise_cons.mp ordered
    have hp := available p List.mem_cons_self
    exact .cons (step_le hp) (ih (step s p.1).2 rest (fun q hq ↦
      available_after hp (available q (List.mem_cons_of_mem _ hq)) (first q hq)))

theorem run_earliest (other : List (Event R × Nat))
    (feasible : other.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2)) :
    List.Forall₂ (· ≤ ·) ((run ⟨[],0,0⟩ (other.map Prod.fst)).map Prod.snd) (other.map Prod.snd) :=
  earliest_from _ other feasible (by simp [Available,Dynamic.Parallel.get])

/-- Every other feasible timetable for this conflict order starts each command at the
same time or later. Independent events are free to overlap or appear in either temporal
order. This compares against arbitrary proposed starts, including ones chosen offline. -/
theorem earliest_issue {plan : List (Command R)} (d : Nat → Nat) (other : List (Event R × Nat))
    (same : other.map Prod.fst = plan.map (timed d))
    (feasible : other.Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2)) :
    List.Forall₂ (· ≤ ·) ((run ⟨[],0,0⟩ (plan.map (timed d))).map Prod.snd) (other.map Prod.snd) := by
  rw [← same]
  exact run_earliest other feasible

end QCCD.Distributed.RetryClock
