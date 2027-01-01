import Runs
/-! # What every behaviour of the machine satisfies -/
namespace QCCD.Distributed.IR
open Lean.Grind Tla
variable {R : Type} [CommRing R]

/-! ## Every behaviour of the machine -/

section Always
variable (N : Net) (M : Model R) (h : Hist) (d : (Wire → Bool) → R)

/-- The inductive invariant: the variables are what the steps taken so far make them. -/
structure Inv (s : State R) : Prop where
  run : Run N s.past
  pc : ∀ p, own p s.past = (N.prog p).take (s.pc p) ∧ s.pc p ≤ (N.prog p).length
  seen : s.seen = IR.seen s.past
  data : s.data = runEv M h (events s.past) d

def Finished (s : State R) : Prop := ∀ p, s.pc p = (N.prog p).length

theorem invariant (σ : Behavior (State R)) (z : (machine N M h d).safety σ) : □(now (Inv N M h d)) σ := by
  refine always_of_step _ _ ?_ ?_ σ z
  · rintro s ⟨pc, sn, dt, past⟩
    exact ⟨by rw [past]; exact .nil, fun p => by rw [past, pc]; simp [own], by rw [sn, past]; rfl, by rw [dt, past]; rfl⟩
  · rintro s t I ⟨p, ⟨a, next, rd, rfl⟩ | ⟨e, u, v, k, ps, ls, next, rd, rfl⟩⟩
    · have grow : own p s.past ++ [a] = (N.prog p).take (s.pc p + 1) := by
        rw [(I.pc p).1, List.take_add_one, next]; rfl
      refine ⟨.more _ ⟨p, a⟩ I.run (by simp only; rw [grow]; exact List.take_prefix _ _) (by rw [← I.seen]; exact rd), ?_, ?_, ?_⟩
      · intro q
        simp only [State.take]
        rw [own_more]
        by_cases hq : q = p
        · subst hq
          have := (List.getElem?_eq_some_iff.mp next).1
          simp only [if_true]; exact ⟨grow, this⟩
        · simp only [hq, Ne.symm hq, if_false, List.append_nil]; exact I.pc q
      · simp only [State.take]; rw [seen_more, I.seen]
      · simp only [State.take]
        rw [events_more, runEv_append, ← I.data]
        cases a.ev <;> simp [runEv, run]
    · exact ⟨I.run, I.pc, I.seen, I.data⟩

variable {N M h d} {w : List Step}

theorem Inv.complete {s : State R} (I : Inv N M h d s) : Finished N s ↔ Complete N s.past := by
  constructor
  · intro f p; rw [(I.pc p).1, f p, List.take_length]
  · intro c p
    have := congrArg List.length ((I.pc p).1.symm.trans (c p))
    rw [List.length_take] at this
    have := (I.pc p).2; omega

theorem Inv.moves {s : State R} (I : Inv N M h d s) (rw_ : Run N w) (cw : Complete N w) :
    Finished N s ∨ ∃ p, Enabled (Do N M h p) s := by
  rcases goes_on rw_ cw I.run with c | ⟨⟨p, a⟩, next, rd⟩
  · exact .inl (I.complete.mpr c)
  · refine .inr ⟨p, _, a, ?_, by rw [I.seen]; exact rd, rfl⟩
    have len : (own p s.past).length = s.pc p := by rw [(I.pc p).1, List.length_take]; have := (I.pc p).2; omega
    obtain ⟨r, eq⟩ := next
    simp only at eq
    rw [← eq, List.append_assoc, List.getElem?_append_right (by omega), len]; simp

/-- **No deadlock.**  At every moment the machine has finished or can go on. -/
theorem never_stuck (rw_ : Run N w) (cw : Complete N w) (σ : Behavior (State R)) (z : (machine N M h d).safety σ) :
    □(now fun s => Finished N s ∨ ∃ p, Enabled (Do N M h p) s) σ :=
  fun n => (invariant N M h d σ z n).moves rw_ cw

def left (N : Net) (s : State R) : Nat := ((List.range N.progs.length).map fun p => (N.prog p).length - s.pc p).sum

theorem sum_lt {f g : Nat → Nat} (l : List Nat) (le : ∀ x ∈ l, f x ≤ g x) (lt : ∃ x ∈ l, f x < g x) :
    (l.map f).sum < (l.map g).sum := by
  have weak : ∀ l : List Nat, (∀ x ∈ l, f x ≤ g x) → (l.map f).sum ≤ (l.map g).sum := by
    intro l; induction l with
    | nil => simp
    | cons a l ih => intro h; simp at h ⊢; have := ih h.2; omega
  induction l with
  | nil => simp at lt
  | cons a l ih =>
    simp only [List.map_cons, List.sum_cons]
    have ha := le a List.mem_cons_self
    have hl := weak l fun x hx => le x (List.mem_cons_of_mem _ hx)
    obtain ⟨x, hx, h⟩ := lt
    rcases List.mem_cons.mp hx with rfl | hx
    · omega
    · have := ih (fun x hx => le x (List.mem_cons_of_mem _ hx)) ⟨x, hx, h⟩; omega

theorem left_down {s t : State R} {p : Nat} (st : Do N M h p s t) : left N t < left N s := by
  obtain ⟨a, next, _, rfl⟩ := st
  have lt := (List.getElem?_eq_some_iff.mp next).1
  apply sum_lt
  · intro q _; simp only [State.take]; split <;> omega
  · refine ⟨p, List.mem_range.mpr ?_, by simp only [State.take, if_true]; omega⟩
    refine Nat.lt_of_not_le fun ge => ?_
    simp [Net.prog, List.getD, List.getElem?_eq_none ge] at lt

/-- A finished machine only stutters. -/
theorem stays_finished {s t : State R} (f : Finished N s) : ¬ (machine N M h d).next s t := by
  rintro ⟨p, ⟨a, next, _⟩ | ⟨_, _, _, _, _, _, next, _⟩⟩ <;> rw [f p] at next <;> simp at next

/-- **Termination.**  Under weak fairness every process comes to its end, and the machine stays so. -/
theorem terminates (rw_ : Run N w) (cw : Complete N w) (σ : Behavior (State R)) (z : (machine N M h d).formula σ) :
    ◇(□(now (Finished N))) σ := by
  obtain ⟨n, f⟩ := reaches (machine N M h d) (Inv N M h d) (Finished N) (left N) (invariant N M h d) (by
    intro s I nf
    obtain ⟨p, en⟩ := (I.moves rw_ cw).resolve_left nf
    refine ⟨Do N M h p, ⟨p, rfl⟩, en, ?_, fun t u _ st => left_down st⟩
    rintro t u It _ et ⟨q, st | ⟨e, u', v, k, ps, ls, _, _, rfl⟩⟩
    · exact .inl (left_down st)
    · refine .inr ⟨rfl, ?_⟩
      obtain ⟨_, a, next, rd, _⟩ := et
      exact ⟨_, a, next, rd, rfl⟩) σ z
  refine ⟨n, fun k => ?_⟩
  induction k with
  | zero => simpa [now, after] using f
  | succ k ih =>
    have st := z.1.2 (n + k)
    simp only [step, orStutter, after, now, Nat.add_zero] at *
    rcases st with st | st
    · exact absurd st (stays_finished ih)
    · rw [show n + (k + 1) = n + k + 1 from rfl, st]; exact ih

/-- **One result.**  Whenever the machine has finished, its ions are in the state that the one
known run gives them. -/
theorem one_result {P : Site} (ok : N.tidy P = true) (rw_ : Run N w) (cw : Complete N w) (σ : Behavior (State R))
    (z : (machine N M h d).safety σ) : □(now fun s => Finished N s → s.data = runEv M h (events w) d) σ := by
  intro n f
  have I := invariant N M h d σ z n
  rw [I.data]
  exact same_result ok rw_ cw I.run (I.complete.mp f) M h d

/-- **Safety.**  At every moment no loading port is kept by two pairs, and no correction was
applied before its readout. -/
theorem always_safe {P : Site} (ok : N.tidy P = true) (σ : Behavior (State R)) (z : (machine N M h d).safety σ) :
    □(now fun s => (∀ p e f, Busy s.past p e → Busy s.past p f → e = f) ∧
      (∀ p e v, (⟨p, .ion (.fixX e v)⟩ : Step) ∈ s.past → ∃ q u, (⟨q, .ion (.readA e u)⟩ : Step) ∈ s.past) ∧
      (∀ p c e v, (⟨p, .ion (.fixZ c e v)⟩ : Step) ∈ s.past → ∃ q u, (⟨q, .ion (.readB e u)⟩ : Step) ∈ s.past)) σ := by
  intro n
  have r := (invariant N M h d σ z n).run
  exact ⟨fun p e f he hf => one_ion ok r he hf, fun p e v => (no_guessing ok r).1, fun p c e v => (no_guessing ok r).2 c⟩

end Always

end QCCD.Distributed.IR
