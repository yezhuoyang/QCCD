import SymbolicClock

/-! Gate-entry heat on QCCDCert's retimed resource clock. An integer unit is the
reciprocal of a common denominator for the declared quanta, rate and gate budget. -/
namespace QCCD.Distributed.ThermalSafety

open SymbolicClock RetryClock Dynamic.Parallel

structure Effect where
  gate : Bool
  cool : Bool
  deposit : Nat

structure Frame (T : Type) where
  start : T
  finish : T
  effect : Effect

structure Heat where
  cursor : Nat
  quanta : Nat

/-- The elapsed-time model accrues heat during waiting and work. Deposits and cooling
take effect at completion. The budget applies immediately before a two-ion gate. -/
def Safe (rate budget : Nat) (h : Heat) : List (Frame Nat) → Prop
  | [] => True
  | f :: rest =>
    let before := h.quanta + rate * (f.start - h.cursor)
    let after := before + rate * (f.finish - f.start) + f.effect.deposit
    h.cursor ≤ f.start ∧ f.start ≤ f.finish ∧
    (f.effect.gate = true → before ≤ budget) ∧
    Safe rate budget ⟨f.finish, if f.effect.cool then 0 else after⟩ rest

structure Summary where
  cursor : Time
  epoch : Time
  base : Nat

def next (s : Summary) (f : Frame Time) : Summary :=
  if f.effect.cool then ⟨f.finish,f.finish,0⟩
  else ⟨f.finish,s.epoch,s.base+f.effect.deposit⟩

def within (rate budget : Nat) (s : Summary) (start : Time) : Bool :=
  s.base ≤ budget && (rate == 0 ||
    start.bounded (s.epoch.advance ((budget - s.base) / rate) none))

def accepted (rate budget : Nat) (s : Summary) : List (Frame Time) → Bool
  | [] => true
  | f :: fs =>
    s.cursor.bounded f.start && f.start.bounded f.finish &&
    (!f.effect.gate || within rate budget s f.start) && accepted rate budget (next s f) fs

def evaluate (d : Nat → Nat) (f : Frame Time) : Frame Nat :=
  ⟨f.start.eval d,f.finish.eval d,f.effect⟩

def Represents (d : Nat → Nat) (rate : Nat) (s : Summary) (h : Heat) :=
  s.epoch.eval d ≤ s.cursor.eval d ∧ h.cursor = s.cursor.eval d ∧
  h.quanta = s.base + rate * (h.cursor - s.epoch.eval d)

private theorem within_sound {rate budget s t} (ok : within rate budget s t)
    (d : Nat → Nat) : s.base + rate * (t.eval d - s.epoch.eval d) ≤ budget := by
  obtain ⟨base,rest⟩ := Bool.and_eq_true_iff.mp ok
  have hb : s.base ≤ budget := of_decide_eq_true base
  rcases Bool.or_eq_true_iff.mp rest with none | limit
  · simp [beq_iff_eq.mp none,hb]
  · by_cases zeroRate : rate = 0
    · simp [zeroRate,hb]
    have h := Time.bounded_sound limit d
    simp [Time.advance_eval] at h
    have le : t.eval d - s.epoch.eval d ≤ (budget-s.base)/rate := by
      exact Nat.sub_le_iff_le_add.mpr (by simpa [Nat.add_comm] using h)
    have cost := (Nat.le_div_iff_mul_le (by omega : 0 < rate)).mp le
    rw [Nat.mul_comm] at cost
    omega

theorem safe_replay {rate budget s h} (fs : List (Frame Time)) (d : Nat → Nat)
    (rep : Represents d rate s h) (pass : accepted rate budget s fs) :
    Safe rate budget h (fs.map (evaluate d)) := by
  induction fs generalizing s h with
  | nil => trivial
  | cons f fs ih =>
    simp only [accepted, Bool.and_eq_true] at pass
    obtain ⟨⟨⟨order,dur⟩,gate⟩,tail⟩ := pass
    have beg := Time.bounded_sound order d
    have ends := Time.bounded_sound dur d
    obtain ⟨epoch,cursor,heat⟩ := rep
    have split (t : Nat) (later : h.cursor ≤ t) :
        h.quanta + rate * (t-h.cursor) = s.base + rate * (t-s.epoch.eval d) := by
      rw [heat,Nat.add_assoc,← Nat.mul_add]
      congr 2
      omega
    have ordered : h.cursor ≤ f.start.eval d := by omega
    refine ⟨ordered,ends,?_,ih ?_ tail⟩
    · intro isGate
      change f.effect.gate = true at isGate
      rw [show (evaluate d f).start = f.start.eval d from rfl, split _ ordered]
      exact within_sound (by simpa [isGate] using gate) d
    · cases cool : f.effect.cool with
      | true => simp [Represents,next,evaluate,cool]
      | false =>
        refine ⟨by simpa [next,cool] using (show s.epoch.eval d ≤ f.finish.eval d by omega),
          by simp [next,evaluate,cool], ?_⟩
        simp only [evaluate,next,cool,Bool.false_eq_true,if_false]
        rw [split _ ordered, Nat.add_assoc s.base, ← Nat.mul_add]
        have gap : f.start.eval d - s.epoch.eval d + (f.finish.eval d - f.start.eval d) =
            f.finish.eval d - s.epoch.eval d := by omega
        rw [gap]
        omega

variable {R : Type} [DecidableEq R]
abbrev Row (R : Type) := Command R × Option Effect

def frames (a : Calendar R) : List (Row R) → List (Frame Time)
  | [] => []
  | (c,e) :: rs =>
    let (t,b) := tick a c
    let tail := frames b rs
    match e with
    | none => tail
    | some op => ⟨t,t.advance c.base.duration c.factory,op⟩ :: tail

/-- Pair each model operation with the actual start and duration returned by QCCDCert. -/
def physical (rs : List (Row R)) (clock : List (Event R × Nat)) : List (Frame Nat) :=
  (rs.zip clock).filterMap fun ((_,e),(ev,t)) ↦ e.map fun op ↦ ⟨t,t+ev.duration,op⟩

theorem frames_exact (rs : List (Row R)) {d a s} (agree : Agrees d a s) :
    (frames a rs).map (evaluate d) =
      physical rs (run s (rs.map fun r ↦ timed d r.1)) := by
  induction rs generalizing a s with
  | nil => rfl
  | cons r rs ih =>
    obtain ⟨c,e⟩ := r
    have tail := ih (tick_eval agree c).2
    cases e <;> simp [frames,physical,run,evaluate,Time.advance_eval,(tick_eval agree c).1,
      timed] at tail ⊢ <;> exact tail

def emptyCalendar (R : Type) : Calendar R := ⟨fun _ ↦ zero,zero,zero⟩

/-- For any finite durations of independently heralded services, every gate in the
bound lane satisfies its ion's heat budget on QCCDCert's actual physical timeline. -/
theorem gate_entry_safe (rs : List (Row R)) (rate budget initial : Nat)
    (pass : accepted rate budget ⟨zero,zero,initial⟩ (frames (emptyCalendar R) rs))
    (d : Nat → Nat) :
    Safe rate budget ⟨0,initial⟩
      (physical rs (run ⟨[],0,0⟩ (rs.map fun r ↦ timed d r.1))) := by
  have agree : Agrees d (emptyCalendar R) (⟨[],0,0⟩ : State R) := by
    simp [Agrees,emptyCalendar,zero,Time.eval,Term.eval,Dynamic.Parallel.get]
  rw [← frames_exact rs agree]
  exact safe_replay _ _ (by simp [Represents,zero,Time.eval,Term.eval]) pass

end QCCD.Distributed.ThermalSafety
