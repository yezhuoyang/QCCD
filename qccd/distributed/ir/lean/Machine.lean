import Tla
import Commute
/-! # The unit programs as one concurrent machine

Every unit and every factory link is a process with a program of its own.  They run at the same
time, each at its own speed, and tell each other things in three ways only: a pair is made, a
message is sent, a loading port is emptied.  The machine is specified as Lamport specifies one,
`Init ∧ □[Next] ∧ WF`, and these hold for every behaviour of it:

`one_ion`       a loading port never holds the ions of two pairs
`no_guessing`   a correction is applied only after the readout it depends on
`never_stuck`   the machine is finished, or some process can do its next statement
`terminates`    with weak fairness, every process comes to its end
`one_result`    however the processes interleave, the ions end in the same state

All of them rest on ONE complete run (`Run`, `Complete`), which the checker is given: what a
process waits for never goes away again, so if the programs can be finished once they are finished
always.

What is random is fixed in advance and arbitrary: `Hist` holds what the detectors will herald and
read.  Lamport and Merz call that a prophecy variable.  A failed attempt changes nothing but the
number of attempts, so for the data it is a stuttering step.
-/
namespace QCCD.Distributed.IR
open Lean.Grind Tla
variable {R : Type} [CommRing R]

/-! ## Programs -/

/-- One statement of a process.  `make` is a link's `try ... until heralded; deliver ...;` : pair `e`
for units `u` and `v`.  Its `ticket` is the place in the queue at each loading port and at each
line (optical channel, factory lane) that it needs. -/
inductive Act
  | make (e u v ticket : Nat) (ports lines : List Nat)
  | receive (e : Nat)
  | ion (x : Ev)                      -- a gate, a readout or a correction on this unit's ions
  | send (e : Nat) (b : Bool) (to : Nat)
  | await (e : Nat) (b : Bool)
  | reset (e port : Nat)
  deriving DecidableEq, Repr

structure Step where
  proc : Nat
  act : Act
  deriving DecidableEq, Repr

structure Net where
  progs : List (List Act)

def Net.prog (N : Net) (p : Nat) : List Act := N.progs.getD p []

structure Make where
  e : Nat
  ticket : Nat
  ports : List Nat
  lines : List Nat
  deriving DecidableEq, Repr

def Act.asMake : Act → Option Make
  | .make e _ _ k ps ls => some ⟨e, k, ps, ls⟩
  | _ => none

def Net.makes (N : Net) : List Make := N.progs.flatten.filterMap Act.asMake

/-! ## The variables the processes share -/

/-- What has been made known: pairs heralded and delivered, messages sent (a message is never
taken back, as in Lamport's Paxos), and ports emptied. -/
structure Seen where
  made : List Nat := []
  msgs : List (Nat × Bool × Nat) := []
  freed : List (Nat × Nat) := []
  deriving DecidableEq, Repr

def Seen.add (k : Seen) (x : Step) : Seen :=
  match x.act with
  | .make e .. => { k with made := e :: k.made }
  | .send e b to => { k with msgs := (e, b, to) :: k.msgs }
  | .reset e p => { k with freed := (e, p) :: k.freed }
  | _ => k

/-- May the process take this step now?  A pair waits for its turn: every pair with a lower ticket
has left the ports it needs, and has been heralded on the lines it needs.  That is the algorithm
of Lamport's "Time, clocks, and the ordering of events" (1978): requests are served in the order
of their timestamps. -/
def ready (N : Net) (k : Seen) (x : Step) : Bool :=
  match x.act with
  | .make _ _ _ ticket ports lines => N.makes.all fun m => decide (ticket ≤ m.ticket) ||
      ((m.ports.all fun p => !ports.contains p || k.freed.contains (m.e, p)) &&
       (m.lines.all fun l => !lines.contains l || k.made.contains m.e))
  | .receive e => k.made.contains e
  | .await e b => k.msgs.contains (e, b, x.proc)
  | _ => true

/-- The event of a step on the ions, if it has one. -/
def Act.pairEv : Act → Option Ev
  | .make e u v .. => some (.pair e u v)
  | _ => none
def Act.ionEv : Act → Option Ev
  | .ion x => some x
  | _ => none
def Act.ev : Act → Option Ev
  | .make e u v .. => some (.pair e u v)
  | .ion x => some x
  | _ => none

def events (t : List Step) : List Ev := t.filterMap fun x => x.act.ev

/-! ## The specification -/

structure State (R : Type) where
  pc : Nat → Nat                    -- how far each process is
  seen : Seen
  tries : Nat                       -- failed attempts so far
  data : (Wire → Bool) → R          -- the ions
  past : List Step                  -- a history variable: the steps taken so far

def State.take (s : State R) (M : Model R) (h : Hist) (x : Step) : State R where
  pc := fun q => if q = x.proc then s.pc q + 1 else s.pc q
  seen := s.seen.add x
  tries := s.tries
  data := match x.act.ev with | some e => e.act M h s.data | none => s.data
  past := s.past ++ [x]

/-- Process `p` does its next statement. -/
def Do (N : Net) (M : Model R) (h : Hist) (p : Nat) : Action (State R) := fun s t =>
  ∃ a, (N.prog p)[s.pc p]? = some a ∧ ready N s.seen ⟨p, a⟩ = true ∧ t = s.take M h ⟨p, a⟩

/-- An attempt of process `p`'s factory fails. -/
def Fail (N : Net) (M : Model R) (h : Hist) (p : Nat) : Action (State R) := fun s t =>
  ∃ e u v k ps ls, (N.prog p)[s.pc p]? = some (.make e u v k ps ls) ∧
    ready N s.seen ⟨p, .make e u v k ps ls⟩ = true ∧
    t = { s with tries := s.tries + 1, data := (Ev.fail e u v).act M h s.data }

/-- `Init ∧ □[Next]_vars ∧ ∀ p : WF(Do p)`.  Fairness asks two things: a process that can go on goes
on, and a factory that keeps trying is heralded one day. -/
def machine (N : Net) (M : Model R) (h : Hist) (d : (Wire → Bool) → R) : Spec (State R) where
  init := fun s => (∀ p, s.pc p = 0) ∧ s.seen = {} ∧ s.data = d ∧ s.past = []
  next := fun s t => ∃ p, Do N M h p s t ∨ Fail N M h p s t
  fair := fun A => ∃ p, A = Do N M h p

/-! ## Runs -/

/-- What process `p` did in a run. -/
def own (p : Nat) (t : List Step) : List Act :=
  t.filterMap fun x => if x.proc = p then some x.act else none

def seen (t : List Step) : Seen := t.foldl Seen.add {}

/-- A run: each step was next in its process's program, and ready when it was taken. -/
inductive Run (N : Net) : List Step → Prop
  | nil : Run N []
  | more (t : List Step) (x : Step) : Run N t → own x.proc t ++ [x.act] <+: N.prog x.proc →
      ready N (seen t) x = true → Run N (t ++ [x])

def Complete (N : Net) (t : List Step) : Prop := ∀ p, own p t = N.prog p

theorem own_more (p : Nat) (t : List Step) (x : Step) :
    own p (t ++ [x]) = own p t ++ if x.proc = p then [x.act] else [] := by
  unfold own; rw [List.filterMap_append]; congr 1; by_cases h : x.proc = p <;> simp [h]

theorem seen_more (t : List Step) (x : Step) : seen (t ++ [x]) = (seen t).add x := by
  simp [seen, List.foldl_append]

theorem mem_own {p : Nat} {t : List Step} {a : Act} : a ∈ own p t ↔ ⟨p, a⟩ ∈ t := by
  unfold own
  simp only [List.mem_filterMap]
  constructor
  · rintro ⟨x, hx, h⟩
    split at h
    · rename_i e; cases x; simp at h e; subst e; subst h; exact hx
    · simp at h
  · intro h; exact ⟨_, h, by simp⟩

theorem Run.own_prefix {N : Net} {t : List Step} (r : Run N t) (p : Nat) : own p t <+: N.prog p := by
  induction r with
  | nil => simp [own]
  | more t x _ next _ ih =>
    rw [own_more]
    by_cases h : x.proc = p
    · subst h; simpa using next
    · simpa [h] using ih

/-! ### What is seen only grows -/

theorem mem_foldl (k : Seen) (t : List Step) :
    (∀ e, e ∈ (t.foldl Seen.add k).made ↔ e ∈ k.made ∨ ∃ x ∈ t, ∃ u v n ps ls, x.act = .make e u v n ps ls) ∧
    (∀ e b to, (e, b, to) ∈ (t.foldl Seen.add k).msgs ↔ (e, b, to) ∈ k.msgs ∨ ∃ x ∈ t, x.act = .send e b to) ∧
    (∀ e p, (e, p) ∈ (t.foldl Seen.add k).freed ↔ (e, p) ∈ k.freed ∨ ∃ x ∈ t, x.act = .reset e p) := by
  induction t generalizing k with
  | nil => simp
  | cons x t ih =>
    obtain ⟨h1, h2, h3⟩ := ih (k.add x)
    refine ⟨fun e => ?_, fun e b to => ?_, fun e p => ?_⟩
    · rw [List.foldl_cons, h1]; cases hx : x.act <;> simp [Seen.add, hx] <;> grind
    · rw [List.foldl_cons, h2]; cases hx : x.act <;> simp [Seen.add, hx] <;> grind
    · rw [List.foldl_cons, h3]; cases hx : x.act <;> simp [Seen.add, hx] <;> grind

theorem mem_made {t : List Step} {e : Nat} :
    e ∈ (seen t).made ↔ ∃ x ∈ t, ∃ u v n ps ls, x.act = .make e u v n ps ls := by
  simpa [seen] using (mem_foldl {} t).1 e
theorem mem_msgs {t : List Step} {e : Nat} {b : Bool} {to : Nat} :
    (e, b, to) ∈ (seen t).msgs ↔ ∃ x ∈ t, x.act = .send e b to := by
  simpa [seen] using (mem_foldl {} t).2.1 e b to
theorem mem_freed {t : List Step} {e p : Nat} :
    (e, p) ∈ (seen t).freed ↔ ∃ x ∈ t, x.act = .reset e p := by
  simpa [seen] using (mem_foldl {} t).2.2 e p

/-- What a step waited for stays: if it was ready after `s`, it is ready after any run that
contains the steps of `s`. -/
theorem ready_mono {N : Net} {s t : List Step} (sub : ∀ x ∈ s, x ∈ t) (x : Step)
    (h : ready N (seen s) x = true) : ready N (seen t) x = true := by
  have made : ∀ e, e ∈ (seen s).made → e ∈ (seen t).made := fun e => by
    rw [mem_made, mem_made]; rintro ⟨y, hy, r⟩; exact ⟨y, sub y hy, r⟩
  have msgs : ∀ e b to, (e, b, to) ∈ (seen s).msgs → (e, b, to) ∈ (seen t).msgs := fun e b to => by
    rw [mem_msgs, mem_msgs]; rintro ⟨y, hy, r⟩; exact ⟨y, sub y hy, r⟩
  have freed : ∀ e p, (e, p) ∈ (seen s).freed → (e, p) ∈ (seen t).freed := fun e p => by
    rw [mem_freed, mem_freed]; rintro ⟨y, hy, r⟩; exact ⟨y, sub y hy, r⟩
  unfold ready at *
  split at h
  · simp only [List.all_eq_true, Bool.or_eq_true, Bool.and_eq_true, decide_eq_true_eq,
      Bool.not_eq_true', List.contains_eq_mem, decide_eq_false_iff_not] at h ⊢
    intro m hm
    rcases h m hm with h | ⟨h1, h2⟩
    · exact .inl h
    · exact .inr ⟨fun p hp => (h1 p hp).imp_right (freed _ _), fun l hl => (h2 l hl).imp_right (made _)⟩
  · simp only [List.contains_eq_mem, decide_eq_true_eq] at h ⊢; exact made _ h
  · simp only [List.contains_eq_mem, decide_eq_true_eq] at h ⊢; exact msgs _ _ _ h
  · rfl

theorem Run.all_ready {N : Net} {t : List Step} (r : Run N t) : ∀ x ∈ t, ready N (seen t) x = true := by
  induction r with
  | nil => simp
  | more t y _ _ rd ih =>
    intro x hx
    rcases List.mem_append.mp hx with h | h
    · exact ready_mono (fun z hz => List.mem_append_left _ hz) x (ih x h)
    · simp at h; subst h; exact ready_mono (fun z hz => List.mem_append_left _ hz) x rd

/-! ## No deadlock -/

/-- If the programs can be finished once, no run gets stuck: a run is complete, or some step is
next in its program and ready. -/
theorem goes_on {N : Net} {w t : List Step} (rw_ : Run N w) (cw : Complete N w) (rt : Run N t) :
    Complete N t ∨ ∃ x : Step, own x.proc t ++ [x.act] <+: N.prog x.proc ∧ ready N (seen t) x = true := by
  have far : (∀ p, own p w <+: own p t) ∨
      ∃ x : Step, own x.proc t ++ [x.act] <+: N.prog x.proc ∧ ready N (seen t) x = true := by
    clear cw
    induction rw_ with
    | nil => exact .inl fun p => by simp [own]
    | more w x _ next rd ih =>
      rcases ih with ih | ih
      · by_cases done : own x.proc w ++ [x.act] <+: own x.proc t
        · refine .inl fun p => ?_
          rw [own_more]
          by_cases h : x.proc = p
          · subst h; simpa using done
          · simpa [h] using ih p
        · refine .inr ⟨x, ?_, ready_mono (fun y hy => ?_) x rd⟩
          · -- this process has done as much here as there
            have le := (ih x.proc).length_le
            have : own x.proc t = own x.proc w := by
              refine ((ih x.proc).eq_of_length ?_).symm
              refine Nat.le_antisymm le (Nat.le_of_not_lt fun lt => done ?_)
              exact List.prefix_of_prefix_length_le next (rt.own_prefix _) (by simpa using lt)
            rw [this]; exact next
          · have := mem_own.mpr (show (⟨y.proc, y.act⟩ : Step) ∈ w from hy)
            exact mem_own.mp ((ih y.proc).subset this)
      · exact .inr ih
  rcases far with far | far
  · refine .inl fun p => ?_
    have h := far p
    rw [cw p] at h
    exact (rt.own_prefix p).eq_of_length (Nat.le_antisymm (rt.own_prefix p).length_le h.length_le)
  · exact .inr far

end QCCD.Distributed.IR
