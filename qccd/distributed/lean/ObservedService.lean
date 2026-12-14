import SymbolicClock

/-! Replay the issue clock at a given tick using only service times already returned by
the hardware. Unfinished Bell requests can be assigned a duration beyond that tick. -/
namespace QCCD.Distributed.ObservedService

open Dynamic.Parallel RetryClock

variable {R : Type} [DecidableEq R]

def Clip (limit a b : Nat) := min limit a = min limit b

private theorem max_clip {l a b x y} (ab : Clip l a b) (xy : Clip l x y) :
    Clip l (max a x) (max b y) := by unfold Clip at *; omega

private theorem add_clip {l a b k : Nat} (h : Clip l a b) :
    Clip l (a+k) (b+k) := by unfold Clip at *; omega

structure Similar (limit : Nat) (a b : State R) : Prop where
  free : ∀ r, Clip limit (get a.avail r) (get b.avail r)
  floor : Clip limit a.floor b.floor
  horizon : Clip limit a.horizon b.horizon

private theorem ready_clip {l} {a b : State R} (h : Similar l a b) (rs : List R) :
    Clip l (ready a rs) (ready b rs) := by
  induction rs with
  | nil => exact h.floor
  | cons r rs ih => exact max_clip (h.free r) ih

def estimate (limit : Nat) (known : Nat → Option Nat) (job : Nat) :=
  (known job).getD limit

/-- The register contains exactly the durations returned by requests finishing strictly
before the limit. Use tick + 1 to include completions at the current tick. -/
def Readback (limit : Nat) (d : Nat → Nat) (known : Nat → Option Nat) (s : State R)
    (p : List (Command R)) : Prop :=
  ∀ item ∈ p.zip (run s (p.map (timed d))), ∀ j ∈ item.1.factory,
    known j = if item.2.2 + item.2.1.duration < limit then some (d j) else none

def windows (limit : Nat) (s : State R) (p : List (Command R)) (d : Nat → Nat) :=
  (run s (p.map (timed d))).map fun (e,t) ↦ (min limit t,min limit (t+e.duration))

private theorem start_clip {l} {a b : State R} (h : Similar l a b) (c : Command R)
    (d u : Nat → Nat) : Clip l (step a (timed d c)).1 (step b (timed u c)).1 := by
  cases g : c.base.global <;> simp [step,timed,g,h.horizon,ready_clip h]

private theorem next_similar {l} {a b : State R} (h : Similar l a b) (c : Command R)
    (d u : Nat → Nat) (fin : Clip l ((step a (timed d c)).1 + (timed d c).duration)
      ((step b (timed u c)).1 + (timed u c).duration)) :
    Similar l (step a (timed d c)).2 (step b (timed u c)).2 := by
  cases g : c.base.global
  · simp only [step,timed,g,Bool.false_eq_true,if_false] at fin ⊢
    refine ⟨?_,h.floor,max_clip h.horizon fin⟩
    intro r
    simp only [get_occupy]
    split
    · exact fin
    · exact h.free r
  · simp only [step,timed,g,if_true] at fin ⊢
    exact ⟨h.free,fin,fin⟩

theorem replay_exact {l d known} (p : List (Command R)) {a b : State R}
    (states : Similar l a b) (bits : Readback l d known a p) :
    windows l a p d = windows l b p (estimate l known) := by
  induction p generalizing a b with
  | nil => rfl
  | cons c cs ih =>
    let u := estimate l known
    let A := step a (timed d c)
    let B := step b (timed u c)
    have start : Clip l A.1 B.1 := start_clip states c d u
    have finish : Clip l (A.1 + (timed d c).duration) (B.1 + (timed u c).duration) := by
      cases factory : c.factory with
      | none => simpa [timed,factory] using add_clip (k := c.base.duration) start
      | some j =>
        have got := bits (c,(timed d c,A.1)) (by simp [run,A]) j (by simp [factory])
        simp only [timed,factory,Option.elim_some] at got ⊢
        split at got
        · simpa [u,estimate,got] using add_clip (k := d j) start
        · simp [u,estimate,got,Clip]; omega
    have rest : Readback l d known A.2 cs := by
      intro x hx j hj
      exact bits x (by simp [run,A] at hx ⊢; exact Or.inr hx) j hj
    have tail := ih (next_similar states c d u finish) rest
    change (min l A.1,min l (A.1 + (timed d c).duration)) :: windows l A.2 cs d =
      (min l B.1,min l (B.1 + (timed u c).duration)) :: windows l B.2 cs u
    rw [show min l A.1 = min l B.1 from start, finish]
    exact congrArg _ tail

structure Stamp where
  start : SymbolicClock.Time
  finish : SymbolicClock.Time

def stamped (a : SymbolicClock.Calendar R) : List (Command R) → List Stamp
  | [] => []
  | c :: tail =>
    let (t,b) := SymbolicClock.tick a c
    ⟨t,t.advance c.base.duration c.factory⟩ :: stamped b tail

def Stamp.window (d : Nat → Nat) (l : Nat) (s : Stamp) :=
  (min l (s.start.eval d),min l (s.finish.eval d))

theorem stamped_exact {a s d} (good : SymbolicClock.Agrees d a s) (p : List (Command R)) (l : Nat) :
    (stamped a p).map (Stamp.window d l) = windows l s p d := by
  induction p generalizing a s with
  | nil => rfl
  | cons c cs ih =>
    have tail := ih (SymbolicClock.tick_eval good c).2
    simpa only [stamped,windows,List.map_cons,run,Stamp.window,SymbolicClock.Time.advance_eval,
      (SymbolicClock.tick_eval good c).1,timed,List.cons.injEq, true_and] using
      congrArg (fun xs ↦ (min l (step s (timed d c)).1,
        min l ((step s (timed d c)).1 + (timed d c).duration)) :: xs) tail

def stamps (p : List (Command R)) := stamped ⟨fun _ ↦ SymbolicClock.zero,
  SymbolicClock.zero,SymbolicClock.zero⟩ p

/-- The entire symbolic table has the same past and present when future durations are
replaced by a value exceeding the clock tick. This covers each issue and each delivery. -/
theorem past_exact (p : List (Command R)) {d l known} (seen : Readback l d known ⟨[],0,0⟩ p) :
    (stamps p).map (Stamp.window d l) =
      (stamps p).map (Stamp.window (estimate l known) l) := by
  have init (v : Nat → Nat) :
      SymbolicClock.Agrees v (⟨fun _ ↦ SymbolicClock.zero,SymbolicClock.zero,SymbolicClock.zero⟩ :
        SymbolicClock.Calendar R) ⟨[],0,0⟩ := by
    simp [SymbolicClock.Agrees,SymbolicClock.zero,SymbolicClock.Time.eval,
      SymbolicClock.Term.eval,Dynamic.Parallel.get]
  exact (stamped_exact (init d) p l).trans
    ((replay_exact p ⟨fun _ ↦ rfl,rfl,rfl⟩ seen).trans (stamped_exact (init _) p l).symm)

end QCCD.Distributed.ObservedService
