/-! # The temporal logic of actions, as far as it is needed here

L. Lamport, "The temporal logic of actions" (TOPLAS 1994).  A behaviour is an infinite sequence of
states, an action a relation between a state and the next one, a temporal formula a predicate on
behaviours.  A specification has Lamport's form

    Init ∧ □[Next]_vars ∧ fairness

where `[Next]_vars` allows steps that change nothing (stuttering), so that a specification with
more detail can implement one with less.

`always_of_step`   the rule INV1: what holds at the start and is kept by every step always holds
`reaches`          the rule WF1 with a variant: weak fairness and a decreasing count reach the goal
-/
namespace QCCD.Distributed.Tla

abbrev Behavior (S : Type) := Nat → S
abbrev Action (S : Type) := S → S → Prop
abbrev Temporal (S : Type) := Behavior S → Prop

variable {S : Type}

/-- The behaviour from its `n`-th state on. -/
def after (n : Nat) (σ : Behavior S) : Behavior S := fun k => σ (n + k)

/-- A state predicate, as a temporal formula: it holds in the first state. -/
def now (P : S → Prop) : Temporal S := fun σ => P (σ 0)
/-- An action, as a temporal formula: the first step is an `A` step. -/
def step (A : Action S) : Temporal S := fun σ => A (σ 0) (σ 1)
/-- `□F`: from every moment on. -/
def always (F : Temporal S) : Temporal S := fun σ => ∀ n, F (after n σ)
/-- `◇F`: from some moment on. -/
def eventually (F : Temporal S) : Temporal S := fun σ => ∃ n, F (after n σ)
/-- `[A]_vars`: an `A` step, or a step that changes nothing. -/
def orStutter (A : Action S) : Action S := fun s t => A s t ∨ t = s
/-- `ENABLED A` -/
def Enabled (A : Action S) (s : S) : Prop := ∃ t, A s t
/-- `WF(A)`: an action that stays enabled from some moment on is taken again and again. -/
def WF (A : Action S) : Temporal S := fun σ =>
  eventually (always (now (Enabled A))) σ → always (eventually (step A)) σ

@[inherit_doc always] prefix:max "□" => always
@[inherit_doc eventually] prefix:max "◇" => eventually

structure Spec (S : Type) where
  init : S → Prop
  next : Action S
  /-- the actions that are not put off for ever -/
  fair : Action S → Prop

/-- `Init ∧ □[Next]_vars` -/
def Spec.safety (Z : Spec S) : Temporal S := fun σ => now Z.init σ ∧ □(step (orStutter Z.next)) σ
/-- `Init ∧ □[Next]_vars ∧ WF(A) ∧ ...` -/
def Spec.formula (Z : Spec S) : Temporal S := fun σ => Z.safety σ ∧ ∀ A, Z.fair A → WF A σ

/-- **INV1.** -/
theorem always_of_step (Z : Spec S) (I : S → Prop) (start : ∀ s, Z.init s → I s)
    (keep : ∀ s t, I s → Z.next s t → I t) (σ : Behavior S) (h : Z.safety σ) : □(now I) σ := by
  intro n
  induction n with
  | zero => exact start _ h.1
  | succ n ih =>
    have st := h.2 n
    simp only [step, after, now, Nat.add_zero] at *
    rcases st with st | st
    · exact keep _ _ ih st
    · rw [st]; exact ih

/-- **WF1, with a variant.**  `I` always holds.  Outside the goal some fair action `A` is enabled
under `I`; every other step keeps it enabled or lowers the count, and an `A` step lowers it.  Then
every fair behaviour reaches the goal. -/
theorem reaches (Z : Spec S) (I G : S → Prop) (count : S → Nat)
    (inv : ∀ σ, Z.safety σ → □(now I) σ)
    (choice : ∀ s, I s → ¬ G s → ∃ A, Z.fair A ∧ Enabled A s ∧
      (∀ t u, I t → count t = count s → Enabled A t → Z.next t u → count u < count t ∨ (count u = count t ∧ Enabled A u)) ∧
      (∀ t u, I t → A t u → count u < count t))
    (σ : Behavior S) (h : Z.formula σ) : ◇(now G) σ := by
  have invσ : ∀ n, I (σ n) := fun n => by simpa [now, after] using inv σ h.1 n
  have steps : ∀ n, Z.next (σ n) (σ (n + 1)) ∨ σ (n + 1) = σ n := fun n => by
    simpa [step, orStutter, after] using h.1.2 n
  have go : ∀ k n, count (σ n) ≤ k → ∃ m, G (σ m) := by
    intro k
    induction k using Nat.strongRecOn with
    | _ k ih =>
      intro n hk
      by_cases g : G (σ n)
      · exact ⟨n, g⟩
      obtain ⟨A, fair, en, keep, down⟩ := choice _ (invσ n) g
      by_cases low : ∃ m, count (σ m) < count (σ n)
      · obtain ⟨m, hm⟩ := low
        exact ih _ (by omega) m (Nat.le_refl _)
      · -- the count stays, so `A` stays enabled: weak fairness takes it, and the count falls
        have stay : ∀ j, count (σ (n + j)) = count (σ n) ∧ Enabled A (σ (n + j)) := by
          intro j
          induction j with
          | zero => exact ⟨rfl, en⟩
          | succ j ij =>
            have no := fun lt => low ⟨n + (j + 1), lt⟩
            rcases steps (n + j) with st | st
            · rcases keep _ _ (invσ _) ij.1 ij.2 st with lt | ⟨eq, e⟩
              · exact absurd (by rw [← ij.1]; exact lt) no
              · exact ⟨eq.trans ij.1, e⟩
            · rw [show n + (j + 1) = n + j + 1 from rfl, st]; exact ij
        have often := h.2 A fair ⟨n, fun j => by simpa [now, after] using (stay j).2⟩
        obtain ⟨j, hj⟩ := often n
        simp only [step, after, Nat.add_zero] at hj
        have lt := down _ _ (invσ _) hj
        exact absurd ⟨n + (j + 1), by rw [← (stay j).1]; exact lt⟩ low
  obtain ⟨m, g⟩ := go _ 0 (Nat.le_refl _)
  exact ⟨m, by simpa [now, after] using g⟩

end QCCD.Distributed.Tla
