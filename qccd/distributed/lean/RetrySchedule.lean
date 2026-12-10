import QCCD.Dynamic.ParallelSchedule

/-! Repricing a fixed physical issue order after stochastic factory waits. -/
namespace QCCD.Distributed.RetryClock

open QCCD.Dynamic.Parallel

structure Command (R : Type) where
  base : Event R
  factory : Option Nat
  done : Bool

variable {R : Type} [DecidableEq R]

def timed (duration : Nat → Nat) (c : Command R) : Event R :=
  {c.base with duration := c.factory.elim c.base.duration duration}

private theorem prefix_state (s : State R) (past : List (Command R)) (a b : Nat → Nat)
    (same : ∀ c ∈ past, ∀ j ∈ c.factory, a j = b j) :
    final s (past.map (timed a)) = final s (past.map (timed b)) := by
  have identical : past.map (timed a) = past.map (timed b) := by
    apply List.map_congr_left
    intro c hc
    cases h : c.factory with
    | none => simp [timed,h]
    | some j => simp [timed,h,same c hc j (by simp [h])]
  rw [identical]

private theorem next_start (s : State R) (past : List (Command R)) (c : Command R)
    (later : List (Command R)) (d : Nat → Nat) :
    ((run s ((past ++ c :: later).map (timed d))).drop past.length).head?.map Prod.snd =
      some (step (final s (past.map (timed d))) (timed d c)).1 := by
  induction past generalizing s with
  | nil => rfl
  | cons h rest ih => simpa [run,final] using ih (step s (timed d h)).2

/-- Changing how long the current factory will take or any future retry time cannot
change this issue time. The two future command sequences may even differ. -/
theorem issue_causal (s : State R) (past : List (Command R)) (c : Command R)
    (xs ys : List (Command R)) (a b : Nat → Nat)
    (same : ∀ k ∈ past, ∀ j ∈ k.factory, a j = b j) :
    ((run s ((past ++ c :: xs).map (timed a))).drop past.length).head?.map Prod.snd =
    ((run s ((past ++ c :: ys).map (timed b))).drop past.length).head?.map Prod.snd := by
  rw [next_start,next_start,prefix_state s past a b same]
  cases h : c.base.global <;> simp [step,timed,h]

/-- Physical locks and precedence edges are fixed before the durations are observed.
QCCDCert's parallel scheduler enforces them for every choice of retry durations. -/
theorem retry_sound (plan : List (Command R)) (d : Nat → Nat) :
    let events := plan.map (timed d)
    let s : State R := ⟨[],0,0⟩
    (run s events).Pairwise (fun a b ↦ Conflict a.1 b.1 → a.2 + a.1.duration ≤ b.2) ∧
    (final s events).horizon ≤ (events.map Event.duration).sum := by
  have tight : Tight (⟨[],0,0⟩ : State R) := by simp [Tight,Dynamic.Parallel.get]
  exact ⟨run_exclusive _ _, by simpa using final_horizon_le (plan.map (timed d)) _ tight⟩

end QCCD.Distributed.RetryClock
