import RetrySchedule

/-! Symbolic start times for QCCDCert's physical issue order. Each Bell request has its own
unknown service time. A term is fixed work plus waits along one predecessor path. -/
namespace QCCD.Distributed.SymbolicClock

open Dynamic.Parallel RetryClock

structure Term where
  fixed : Nat
  jobs : List Nat

def Term.eval (d : Nat → Nat) (t : Term) := t.fixed + (t.jobs.map d).sum

def Term.bounded (a b : Term) := decide (a.fixed ≤ b.fixed ∧ a.jobs.Sublist b.jobs)

theorem Term.bounded_sound {a b : Term} (h : a.bounded b) (d : Nat → Nat) :
    a.eval d ≤ b.eval d := by
  obtain ⟨fixed, jobs⟩ := of_decide_eq_true h
  have grow {xs ys : List Nat} (sub : xs.Sublist ys) : (xs.map d).sum ≤ (ys.map d).sum := by
    induction sub with
    | slnil => simp
    | cons x _ ih => simp; omega
    | cons₂ x _ ih => simpa using ih
  exact Nat.add_le_add fixed (grow jobs)

inductive Time where
  | path (term : Term)
  | join (left right : Time)

def Time.eval (d : Nat → Nat) : Time → Nat
  | .path t => t.eval d
  | .join a b => max (a.eval d) (b.eval d)

def Time.covers (t : Term) : Time → Bool
  | .path u => t.bounded u
  | .join a b => a.covers t || b.covers t

theorem Time.covers_sound (t : Term) (x : Time) (h : x.covers t) (d : Nat → Nat) :
    t.eval d ≤ x.eval d := by
  induction x with
  | path u => exact Term.bounded_sound h d
  | join a b ha hb =>
    rcases Bool.or_eq_true_iff.mp h with left | right
    · exact Nat.le_trans (ha left) (Nat.le_max_left ..)
    · exact Nat.le_trans (hb right) (Nat.le_max_right ..)

def Time.bounded : Time → Time → Bool
  | .path t, other => other.covers t
  | .join a b, other => a.bounded other && b.bounded other

theorem Time.bounded_sound {a b : Time} (h : a.bounded b) (d : Nat → Nat) :
    a.eval d ≤ b.eval d := by
  induction a with
  | path t => exact covers_sound t b h d
  | join x y hx hy =>
    obtain ⟨left,right⟩ := Bool.and_eq_true_iff.mp h
    exact Nat.max_le.mpr ⟨hx left,hy right⟩

def Time.latest (a b : Time) : Time :=
  if a.bounded b then b else if b.bounded a then a else .join a b

theorem Time.latest_eval (a b : Time) (d : Nat → Nat) :
    (a.latest b).eval d = max (a.eval d) (b.eval d) := by
  unfold latest
  split <;> rename_i h
  · exact (Nat.max_eq_right (bounded_sound h d)).symm
  split <;> rename_i g
  · exact (Nat.max_eq_left (bounded_sound g d)).symm
  · rfl

def Time.advance (fixed : Nat) (wait : Option Nat) : Time → Time
  | .path t => .path (match wait with
    | none => {t with fixed := t.fixed + fixed}
    | some j => {t with jobs := j :: t.jobs})
  | .join a b => .join (a.advance fixed wait) (b.advance fixed wait)

theorem Time.advance_eval (a : Time) (d : Nat → Nat) (k : Nat) (job : Option Nat) :
    (a.advance k job).eval d = a.eval d + job.elim k d := by
  induction a with
  | path t => cases job <;> simp [advance,eval,Term.eval,Nat.add_assoc,Nat.add_comm,Nat.add_left_comm]
  | join x y hx hy => simp only [advance,eval,hx,hy]; omega

def zero : Time := .path ⟨0,[]⟩

variable {R : Type} [DecidableEq R]

structure Calendar (R : Type) where
  free : R → Time
  floor : Time
  horizon : Time

def Agrees (d : Nat → Nat) (a : Calendar R) (s : State R) : Prop :=
  (∀ r, (a.free r).eval d = get s.avail r) ∧ a.floor.eval d = s.floor ∧
  a.horizon.eval d = s.horizon

def available (a : Calendar R) : List R → Time
  | [] => a.floor
  | r :: rs => (a.free r).latest (available a rs)

theorem available_eval {d a s} (h : Agrees d a s) (rs : List R) :
    (available a rs).eval d = ready s rs := by
  induction rs with
  | nil => exact h.2.1
  | cons r rs ih => simp [available,Time.latest_eval,h.1,ih,ready]

def tick (a : Calendar R) (c : Command R) : Time × Calendar R :=
  let start := if c.base.global then a.horizon else available a c.base.resources
  let finish := start.advance c.base.duration c.factory
  (start, if c.base.global then ⟨a.free,finish,finish⟩ else
    ⟨fun r ↦ if r ∈ c.base.resources then finish else a.free r,a.floor,a.horizon.latest finish⟩)

theorem tick_eval {d a s} (h : Agrees d a s) (c : Command R) :
    (tick a c).1.eval d = (step s (timed d c)).1 ∧
    Agrees d (tick a c).2 (step s (timed d c)).2 := by
  cases g : c.base.global <;>
    simp [tick,step,timed,g,Agrees,Time.advance_eval,Time.latest_eval,available_eval h,
      h.1,h.2.1,h.2.2,get_occupy] <;> intro r <;> split <;> simp [Time.advance_eval,available_eval h,h.1]

def starts (a : Calendar R) : List (Command R) → List Time
  | [] => []
  | c :: cs => (tick a c).1 :: starts (tick a c).2 cs

/-- Evaluating the symbolic schedule yields the actual QCCDCert issue ticks for every
assignment of factory durations, including simultaneous deliveries. -/
theorem starts_exact {d a s} (h : Agrees d a s) (cs : List (Command R)) :
    (starts a cs).map (Time.eval d) = (run s (cs.map (timed d))).map Prod.snd := by
  induction cs generalizing a s with
  | nil => rfl
  | cons c cs ih => simp [starts,run,(tick_eval h c).1,ih (tick_eval h c).2]

def clock (p : List (Command R)) := starts ⟨fun _ ↦ zero,zero,zero⟩ p

theorem clock_exact (p : List (Command R)) (d : Nat → Nat) :
    (clock p).map (Time.eval d) = (run ⟨[],0,0⟩ (p.map (timed d))).map Prod.snd :=
  starts_exact (s := ⟨[],0,0⟩) (by simp [Agrees,zero,Time.eval,Term.eval,Dynamic.Parallel.get]) p

end QCCD.Distributed.SymbolicClock
