import Always
/-! # The checker, and what its answer means

`accept` reads the source circuit, the distributed circuit, the programs of the units and links, and
one run: what the hardware did, step by step, with the times on its clock.  `accept_sound` says
what `true` means, and it speaks about every behaviour of the machine, not about that run.  `lake`,
Mathlib and QCCDCert are not needed:

    lean --run Main.lean case.txt
-/
namespace QCCD.Distributed.IR
open Lean.Grind Tla
variable {R : Type} [CommRing R]

/-! ## Every qubit keeps the order of its gates -/

def Gate.wires (g : Gate) : List Nat := g.t.toList ++ g.zs

/-- Two gates that share no qubit.  Only such gates may be exchanged: gates on a common qubit keep
the order the circuit gives them, whether they commute or not. -/
def Gate.apart (a b : Gate) : Bool := a.wires.all fun q => !b.wires.contains q

theorem apart_free (a b : Gate) (h : a.apart b = true) : a.free b = true := by
  obtain ⟨n, zs, t⟩ := a; obtain ⟨n', zs', t'⟩ := b
  simp only [Gate.apart, Gate.wires, List.all_eq_true, List.mem_append, Option.mem_toList,
    Bool.not_eq_true', List.contains_eq_mem, decide_eq_false_iff_not] at h
  simp only [Gate.free, Bool.and_eq_true, Option.all_eq_true, Bool.not_eq_true', List.contains_eq_mem,
    decide_eq_false_iff_not, decide_eq_true_eq]
  grind

theorem reorders_keeps (l t : List Gate) (h : reorders Gate.apart t l = true) (q : Nat) :
    at' Gate.wires q t = at' Gate.wires q l := by
  have pulls : ∀ (a : Gate) (l l' : List Gate), pull Gate.apart a l = some l' →
      at' Gate.wires q l = at' Gate.wires q [a] ++ at' Gate.wires q l' := by
    intro a l
    induction l with
    | nil => intro l' h; simp [pull] at h
    | cons b l ih =>
      intro l' h
      unfold pull at h
      split at h
      · rename_i e; subst e; simp at h; subst h; simp [at', List.filter_cons]; split <;> rfl
      · split at h
        · rename_i f
          cases hp : pull Gate.apart a l with
          | none => simp [hp] at h
          | some r =>
            simp [hp] at h; subst h
            have := ih _ hp
            simp only [Gate.apart, List.all_eq_true, Bool.not_eq_true', List.contains_eq_mem, decide_eq_false_iff_not] at f
            by_cases ha : q ∈ a.wires
            · simp_all [at']
            · simp_all [at', List.filter_cons]
        · simp at h
  induction t generalizing l with
  | nil => cases l <;> simp [reorders] at h; rfl
  | cons a t ih =>
    unfold reorders at h
    split at h
    · rename_i l' hp
      rw [pulls a l l' hp, ← ih _ h, show a :: t = [a] ++ t from rfl]
      simp only [at', List.filter_append]
    · simp at h

def Ev.isGate : Ev → Bool | .gate .. => true | _ => false

/-- The same for the steps of the units: two gates pass each other only when they share no ion, any
other two steps also when both leave the shared ions alone. -/
def Ev.passes (a b : Ev) : Bool :=
  a.free b && (!a.isGate || !b.isGate || a.wires.all fun w => !b.wires.contains w)

theorem passes_free (a b : Ev) (h : a.passes b = true) : a.free b = true := by
  simp only [Ev.passes, Bool.and_eq_true] at h; exact h.1

/-! ## The run of the hardware -/

/-- One step of the hardware, or one failed attempt of a factory at the step `make`, with the times
at which it began and ended. -/
structure Entry where
  step : Step
  ok : Bool
  start : Nat
  stop : Nat
  deriving DecidableEq, Repr

def did (t : List Entry) : List Step := (t.filter Entry.ok).map Entry.step

/-- Does every process follow its program to the end, taking each step when it is ready?  `left`
is what each process still has to do. -/
def follow (N : Net) : List (List Act) → Seen → List Entry → Bool
  | left, _, [] => left.all List.isEmpty
  | left, k, x :: t =>
    match left.getD x.step.proc [] with
    | [] => false
    | a :: as => decide (a = x.step.act) && ready N k x.step &&
      if x.ok then follow N (left.set x.step.proc as) (k.add x.step) t
      else (match a with | .make .. => true | _ => false) && follow N left k t

/-- A list that passes `follow` is a behaviour of the machine that finishes. -/
theorem follow_behaves (N : Net) (M : Model R) (h : Hist) (d : (Wire → Bool) → R) (t : List Entry) :
    ∀ (left : List (List Act)) (s : State R), follow N left s.seen t = true → left.length = N.progs.length →
      (∀ p, left.getD p [] = (N.prog p).drop (s.pc p) ∧ s.pc p ≤ (N.prog p).length) →
      ∃ σ : Behavior (State R), σ 0 = s ∧ (∀ n, orStutter (machine N M h d).next (σ n) (σ (n + 1))) ∧
        ∃ n, (σ n).past = s.past ++ did t ∧ (σ n).tries = s.tries + (t.filter fun x => !x.ok).length ∧
          Finished N (σ n) := by
  have go : ∀ {s s' : State R} {P : State R → Prop}, (machine N M h d).next s s' →
      (∃ σ : Behavior (State R), σ 0 = s' ∧ (∀ n, orStutter (machine N M h d).next (σ n) (σ (n + 1))) ∧ ∃ n, P (σ n)) →
      ∃ σ : Behavior (State R), σ 0 = s ∧ (∀ n, orStutter (machine N M h d).next (σ n) (σ (n + 1))) ∧ ∃ n, P (σ n) := by
    rintro s s' P st ⟨σ, z, ss, n, hn⟩
    refine ⟨fun n => match n with | 0 => s | n + 1 => σ n, rfl, ?_, n + 1, hn⟩
    intro n
    cases n with
    | zero => exact .inl (by simpa [z] using st)
    | succ n => exact ss n
  induction t with
  | nil =>
    intro left s f _ inv
    refine ⟨fun _ => s, rfl, fun _ => .inr rfl, 0, by simp [did], by simp, fun p => ?_⟩
    simp only [follow, List.all_eq_true] at f
    have e : left.getD p [] = [] := by
      by_cases hp : p < left.length
      · simp only [List.getD, List.getElem?_eq_getElem hp, Option.getD_some]
        simpa using f _ (List.getElem_mem hp)
      · simp [List.getD, List.getElem?_eq_none (Nat.le_of_not_lt hp)]
    have := (inv p).1.symm.trans e
    have := List.drop_eq_nil_iff.mp this
    exact Nat.le_antisymm (inv p).2 this
  | cons x t ih =>
    intro left s f len inv
    obtain ⟨⟨p, act⟩, good, start, stop⟩ := x
    unfold follow at f
    simp only at f
    split at f
    · simp at f
    · rename_i a as hl
      simp only [Bool.and_eq_true, decide_eq_true_eq] at f
      obtain ⟨⟨rfl, rd⟩, f⟩ := f
      have dr := (inv p).1.symm.trans hl
      have next : (N.prog p)[s.pc p]? = some a := by
        have := congrArg (·[0]?) dr; simpa using this
      have lt := (List.getElem?_eq_some_iff.mp next).1
      have hp : p < left.length := by
        rw [len]; refine Nat.lt_of_not_le fun ge => ?_
        simp [Net.prog, List.getD, List.getElem?_eq_none ge] at lt
      cases good with
      | true =>
        simp only [if_true] at f
        obtain ⟨σ, z, ss, n, h1, h2, h3⟩ := ih (left.set p as) (s.take M h ⟨p, a⟩) f (by simpa using len) (fun q => by
          simp only [State.take]
          by_cases hq : q = p
          · subst hq
            refine ⟨?_, by simp; omega⟩
            have : (N.prog q).drop (s.pc q + 1) = as := by
              rw [← List.drop_drop, dr]; rfl
            simp [List.getD, hp, this]
          · simp only [hq, if_false]
            refine ⟨?_, (inv q).2⟩
            rw [← (inv q).1]
            simp [List.getD, List.getElem?_set_ne (Ne.symm hq)])
        refine go (s' := s.take M h ⟨p, a⟩) (P := fun u => u.past = _ ∧ u.tries = _ ∧ Finished N u)
          ⟨p, .inl ⟨a, next, rd, rfl⟩⟩ ⟨σ, z, ss, n, ?_, ?_, h3⟩
        · rw [h1]; simp [State.take, did]
        · rw [h2]; simp [State.take]
      | false =>
        simp only [Bool.false_eq_true, if_false, Bool.and_eq_true] at f
        obtain ⟨mk, f⟩ := f
        cases a <;> simp at mk
        obtain ⟨σ, z, ss, n, h1, h2, h3⟩ := ih left { s with tries := s.tries + 1 } f len inv
        refine go (s' := { s with tries := s.tries + 1 }) (P := fun u => u.past = _ ∧ u.tries = _ ∧ Finished N u)
          ⟨p, .inr ⟨_, _, _, _, _, _, next, rd, rfl⟩⟩ ⟨σ, z, ss, n, ?_, ?_, h3⟩
        · rw [h1]; simp [did]
        · rw [h2]; simp; omega

/-! ## The clock

"Time, clocks, and the ordering of events in a distributed system" (Lamport, 1978) orders the steps
of a run by what could have influenced what, and asks of a clock only that it respects that order. -/

/-- `x` tells `y` something `y` waits for: its pair is there, its bit was sent, an earlier pair has
left a port or a line that `y` needs.  `ms`: the pairs of the programs. -/
def tellsBy (ms : List Make) (x y : Step) : Bool :=
  match x.act, y.act with
  | .make e .., .receive e' => decide (e = e')
  | .send e b to, .await e' b' => decide (e = e' ∧ b = b' ∧ to = y.proc)
  | .reset e p, .make _ _ _ k ps _ => ps.contains p && ms.any fun m => decide (m.e = e ∧ m.ticket < k)
  | .make _ _ _ k _ ls, .make _ _ _ k' _ ls' => decide (k < k') && ls.any ls'.contains
  | _, _ => false

def tells (N : Net) (x y : Step) : Bool := tellsBy N.makes x y

/-- `a → b`: Lamport's happened-before, on the entries of a run. -/
inductive Before (N : Net) (t : List Entry) : Entry → Entry → Prop
  | own (a b) : [a, b].Sublist t → a.step.proc = b.step.proc → Before N t a b
  | told (a b) : a ∈ t → b ∈ t → a.ok = true → tells N a.step b.step = true → Before N t a b
  | trans (a b c) : Before N t a b → Before N t b c → Before N t a c

def Act.isSource : Act → Bool | .make .. | .send .. | .reset .. => true | _ => false
def Act.isTarget : Act → Bool | .make .. | .receive .. | .await .. => true | _ => false

/-- A message takes its time; a pair or a port is there at once. -/
def Act.flight (n : Nat) : Act → Nat | .send .. => n | _ => 0

/-- The entries of one process follow each other in time. -/
def ordered : Nat → List Entry → Bool
  | _, [] => true
  | c, x :: t => decide (c ≤ x.start) && decide (x.start ≤ x.stop) && ordered x.stop t

/-- The clock of the run respects what each process did in turn and what the processes told each
other. -/
def clocked (N : Net) (flight : Nat) (t : List Entry) : Bool :=
  (t.all fun x => decide (x.step.proc < N.progs.length)) &&
  ((List.range N.progs.length).all fun p => ordered 0 (t.filter fun x => decide (x.step.proc = p))) &&
  let ms := N.makes
  let to := t.filter fun x => x.step.act.isTarget
  (t.filter fun x => x.ok && x.step.act.isSource).all fun x =>
    to.all fun y => !tellsBy ms x.step y.step || decide (x.stop + x.step.act.flight flight ≤ y.start)

theorem ordered_mem {t : List Entry} : ∀ {c : Nat}, ordered c t = true → ∀ x ∈ t, c ≤ x.start ∧ x.start ≤ x.stop := by
  induction t with
  | nil => simp
  | cons y t ih =>
    intro c h x hx
    simp only [ordered, Bool.and_eq_true, decide_eq_true_eq] at h
    rcases List.mem_cons.mp hx with rfl | hx
    · exact h.1
    · have := ih h.2 x hx; omega

theorem ordered_pair {t : List Entry} {a b : Entry} : ∀ {c : Nat}, ordered c t = true → [a, b].Sublist t → a.stop ≤ b.start := by
  induction t with
  | nil => intro _ _ s; simp at s
  | cons y t ih =>
    intro c h s
    simp only [ordered, Bool.and_eq_true] at h
    cases s with
    | cons _ s => exact ih h.2 s
    | cons₂ _ s => exact (ordered_mem h.2 b (by simpa using s)).1

/-- **The clock condition.**  If `a` happened before `b`, then `a` ended before `b` began. -/
theorem clock_condition {N : Net} {f : Nat} {t : List Entry} (ok : clocked N f t = true) {a b : Entry} (h : Before N t a b) :
    a.stop ≤ b.start := by
  simp only [clocked, Bool.and_eq_true, List.all_eq_true, decide_eq_true_eq, List.mem_range, List.mem_filter,
    Bool.or_eq_true, Bool.not_eq_true'] at ok
  obtain ⟨⟨procs, own⟩, told⟩ := ok
  have both : a.stop ≤ b.start ∧ b ∈ t := by
    induction h with
    | own a b s same =>
      have hb : b ∈ t := s.subset (by simp)
      refine ⟨ordered_pair (own _ (procs b hb)) ?_, hb⟩
      have := s.filter fun x => decide (x.step.proc = b.step.proc)
      simpa [same] using this
    | told a b ha hb good s =>
      refine ⟨?_, hb⟩
      have src : a.step.act.isSource = true := by
        revert s; unfold tells tellsBy; cases a.step.act <;> simp [Act.isSource]
      have tgt : b.step.act.isTarget = true := by
        revert s; unfold tells tellsBy; cases a.step.act <;> cases b.step.act <;> simp [Act.isTarget]
      have := (told a ⟨ha, by simp [good, src]⟩ b ⟨hb, tgt⟩).resolve_left (by simp [show tellsBy N.makes a.step b.step = true from s])
      omega
    | trans a b c _ _ h1 h2 =>
      have := (ordered_mem (own _ (procs b h1.2)) b (by simp [h1.2])).2
      exact ⟨by omega, h2.2⟩
  exact both.1

/-! ## The verdict -/

structure Case where
  source : List (Gate × Option Nat)     -- a gate, and the qubit it is relayed through, if any
  circuit : List Stmt                   -- the distributed circuit
  net : Net                             -- the programs of the units and links
  site : Site                           -- where everything is
  ran : List Entry                      -- what the hardware did
  flight : Nat                          -- how long a message takes

/-- The conditions, each with what it says. -/
def parts (c : Case) : List (String × Bool) :=
  [("every copy is opened, read only while open, and erased", openAfter [] c.circuit == some []),
   ("the distributed circuit is the source circuit, every qubit's gates in their order",
      reorders Gate.apart (erase c.circuit) (expand c.source)),
   ("every program touches only its own ions, between their arrival and their reset, and uses only bits it knows",
      c.net.tidy c.site),
   ("the hardware followed the programs to their end and waited where they say",
      follow c.net c.net.progs {} c.ran),
   ("the programs together do the distributed circuit", reorders Ev.passes (events (did c.ran)) (lower c.circuit)),
   ("the times respect what happened before what", clocked c.net c.flight c.ran)]

def accept (c : Case) : Bool := (parts c).all Prod.snd

/-- The machine of a case, started with `ψ` on the data ions and nothing on the others. -/
noncomputable def Case.machine (c : Case) (M : Model R) (h : Hist) (ψ : (Nat → Bool) → R) : Spec (State R) :=
  IR.machine c.net M h (holds [] ψ)

/-- **The run that was checked is a behaviour of the machine**, and it finishes. -/
theorem accept_ran (c : Case) (ok : accept c = true) (M : Model R) (h : Hist) (ψ : (Nat → Bool) → R) :
    ∃ σ, (c.machine M h ψ).safety σ ∧ ∃ n, (σ n).past = did c.ran ∧
      (σ n).tries = (c.ran.filter fun x => !x.ok).length ∧ Finished c.net (σ n) := by
  simp only [accept, parts, List.all_cons, List.all_nil, Bool.and_true, Bool.and_eq_true] at ok
  obtain ⟨σ, z, ss, n, h1, h2, h3⟩ := follow_behaves c.net M h (holds [] ψ) c.ran c.net.progs
    ⟨fun _ => 0, {}, 0, holds [] ψ, []⟩ ok.2.2.2.1 rfl (fun p => by simp [Net.prog])
  refine ⟨σ, ⟨?_, fun n => by simpa [step, after] using ss n⟩, n, by simpa using h1, by simpa using h2, h3⟩
  simp only [now, z, Case.machine, IR.machine]; simp

/-- **What `accept` means.**  For every reading of the gates' names, every outcome of the heralds and
readouts, every state of the data (entangled with anything outside the machine), and every behaviour
of the machine, that is, however fast each unit is and however often each factory fails:

1. at every moment, no loading port is kept by two pairs, and no correction came before its readout;
2. at every moment, the machine has finished or some process can go on;
3. if no process is held up for ever, the machine finishes;
4. when it has finished, the data is in the state the source circuit gives, and every
   communication ion is clean. -/
theorem accept_sound (c : Case) (ok : accept c = true) (M : Model R) (h : Hist) (ψ : (Nat → Bool) → R)
    (σ : Behavior (State R)) (z : (c.machine M h ψ).safety σ) :
    □(now fun s => (∀ p e f, Busy s.past p e → Busy s.past p f → e = f) ∧
      (∀ p e v, (⟨p, .ion (.fixX e v)⟩ : Step) ∈ s.past → ∃ q u, (⟨q, .ion (.readA e u)⟩ : Step) ∈ s.past) ∧
      (∀ p c e v, (⟨p, .ion (.fixZ c e v)⟩ : Step) ∈ s.past → ∃ q u, (⟨q, .ion (.readB e u)⟩ : Step) ∈ s.past)) σ ∧
    □(now fun s => Finished c.net s ∨ ∃ p, Enabled (Do c.net M h p) s) σ ∧
    ((c.machine M h ψ).formula σ → ◇(□(now (Finished c.net))) σ) ∧
    □(now fun s => Finished c.net s →
      s.data = fun x => weight M c.circuit * holds [] (runGates M (c.source.map Prod.fst) ψ) x) σ := by
  obtain ⟨σ', z', n', e, _, f⟩ := accept_ran c ok M h ψ
  have I := invariant c.net M h (holds [] ψ) σ' z' n'
  have run : Run c.net (did c.ran) := by have := I.run; simp only [after, Nat.add_zero] at this; rwa [e] at this
  have all : Complete c.net (did c.ran) := by
    have := I.complete.mp (by simpa [after] using f)
    simp only [after, Nat.add_zero] at this; rwa [e] at this
  simp only [accept, parts, List.all_cons, List.all_nil, Bool.and_true, Bool.and_eq_true, beq_iff_eq] at ok
  obtain ⟨wf, src, tidy, _, same, _⟩ := ok
  refine ⟨always_safe tidy σ z, never_stuck run all σ z, terminates run all σ, fun n fin => ?_⟩
  rw [one_result tidy run all σ z n fin]
  have t := reorders_sound (Ev.act M h) Ev.passes (fun a b f s => events_commute M h a b (passes_free a b f) s)
    _ (lower c.circuit) (holds [] ψ) same
  have g := reorders_sound (fun (g : Gate) => (g.op M).act) Gate.apart
    (fun a b f s => gates_commute M a b (apart_free a b f) s) (erase c.circuit) (expand c.source) ψ src
  rw [show runEv M h (events (did c.ran)) (holds [] ψ) = runEv M h (lower c.circuit) (holds [] ψ) from t,
    lower_correct M h c.circuit [] [] ψ wf,
    show runGates M (erase c.circuit) ψ = runGates M (c.source.map Prod.fst) ψ from g.trans (expand_same M c.source ψ)]

/-! ## Retries and weights -/

/-- A failed attempt does nothing to the data, to an open copy or to another pair. -/
theorem failed_attempt (M : Model R) (h : Hist) (e u v : Nat) (φ : (Wire → Bool) → R) :
    (Ev.fail e u v).act M h φ = φ := rfl

def total (f : Nat → R) : Nat → R
  | 0 => 0
  | n + 1 => total f n + f n

/-- If one attempt is heralded with probability `p`, the chance that a pair arrives within `n`
attempts is `1 - (1-p)^n`. -/
theorem heralded_within (p : R) (n : Nat) : total (fun i => (1 - p) ^ i * p) n = 1 - (1 - p) ^ n := by
  induction n with
  | zero => simp [total]; grind
  | succ n ih => simp only [total, ih]; grind

/-- The assumptions on the gates' numbers can be met: here in the integers modulo 7, where 2 is
one over the square root of 2.  The complex numbers are the physical case. -/
def sample : Model (Fin 7) where
  G n u i j := if n = "cx" then (if (i != hd u) = j then 1 else 0) else if i = j then 1 else 0
  cx := by intro u i j; simp
  r := 2
  half := by decide

/-- One pair used and erased has four outcomes of the two readouts, each of weight one quarter:
together they are the whole channel. -/
theorem outcomes_total (M : Model R) :
    (M.r * M.r) * (M.r * M.r) + (M.r * M.r) * (M.r * M.r) + (M.r * M.r) * (M.r * M.r) +
      (M.r * M.r) * (M.r * M.r) = 1 := by
  have := M.half; grind

end QCCD.Distributed.IR
