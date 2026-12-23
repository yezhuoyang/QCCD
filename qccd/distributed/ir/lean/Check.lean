import Correct
/-! # The checker, and what its answer means

`accept` reads four things: the source circuit, the distributed circuit, the machine's placement
and one run (the events the hardware program performs, in the order of its clock).  `accept_sound`
says what `true` means.  `lake`, Mathlib and QCCDCert are not needed:

    lean --run Main.lean case.txt
-/
namespace QCCD.Distributed.IR
open Lean.Grind
variable {R : Type} [CommRing R]

/-! ## Which gates and which events may change places -/

def Gate.free (a b : Gate) : Bool :=
  (a.t.all fun t => !b.zs.contains t && decide (b.t ≠ some t)) && (b.t.all fun t => !a.zs.contains t)

theorem gates_commute (M : Model R) (a b : Gate) (f : a.free b = true) (ψ : (Nat → Bool) → R) :
    (a.op M).act ((b.op M).act ψ) = (b.op M).act ((a.op M).act ψ) := by
  apply act_comm
  unfold Gate.free at f
  simp only [Bool.and_eq_true] at f
  refine ⟨?_, ?_⟩
  · intro t ht
    have := f.1; simp only [Gate.op] at ht; rw [ht] at this
    simpa [Gate.op] using this
  · intro t ht
    have := f.2; simp only [Gate.op] at ht; rw [ht] at this
    simpa [Gate.op] using this

/-- The wires an event changes, and the wires it only reads. -/
def Ev.sets : Ev → List Wire
  | .gate _ _ _ t => (t.map Wire.q).toList
  | .fail .. => []
  | .pair e _ _ => [.a e, .b e]
  | .sign .. | .fixZ .. => []
  | .copy _ e _ | .readA e _ => [.a e]
  | .flip e _ | .fixX e _ | .turn e _ | .readB e _ => [.b e]
def Ev.reads : Ev → List Wire
  | .gate _ _ zs _ => zs.map Ref.wire
  | .pair e _ _ => [.a e]
  | .sign e _ => [.a e]
  | .copy c _ _ => [c.wire]
  | .fixZ c _ _ => [.q c]
  | _ => []

def Ev.free (a b : Ev) : Bool :=
  a.sets.all (fun w => !b.sets.contains w && !b.reads.contains w) &&
  b.sets.all (fun w => !a.reads.contains w)

theorem ops_sets (M : Model R) (h : Hist) (e : Ev) (o : Op Wire R) (mem : o ∈ e.ops M h) :
    (∀ t, o.t = some t → t ∈ e.sets) ∧ (∀ z ∈ o.zs, z ∈ e.reads) := by
  cases e <;> simp [Ev.ops, take, xIf, zIf] at mem <;> try subst mem
  case gate => simp [Ev.sets, Ev.reads]
  case pair => rcases mem with rfl | rfl <;> simp [Ev.sets, Ev.reads]
  all_goals simp [Ev.sets, Ev.reads]

theorem ops_commute (as bs : List (Op Wire R)) (f : ∀ a ∈ as, ∀ b ∈ bs, a.Free b)
    (φ : (Wire → Bool) → R) :
    run Op.act as (run Op.act bs φ) = run Op.act bs (run Op.act as φ) := by
  have one : ∀ (a : Op Wire R) (bs : List (Op Wire R)), (∀ b ∈ bs, a.Free b) → ∀ φ,
      a.act (run Op.act bs φ) = run Op.act bs (a.act φ) := by
    intro a bs
    induction bs with
    | nil => intro _ φ; rfl
    | cons b bs ih =>
      intro f φ
      rw [run_cons, ih (fun c hc => f c (List.mem_cons_of_mem _ hc)), act_comm a b (f b List.mem_cons_self), run_cons]
  induction as generalizing φ with
  | nil => rfl
  | cons a as ih =>
    rw [run_cons, one a bs (f a List.mem_cons_self), ih (fun c hc => f c (List.mem_cons_of_mem _ hc)), run_cons]

theorem events_commute (M : Model R) (h : Hist) (a b : Ev) (f : a.free b = true)
    (φ : (Wire → Bool) → R) : a.act M h (b.act M h φ) = b.act M h (a.act M h φ) := by
  apply ops_commute
  intro x hx y hy
  obtain ⟨xs, xr⟩ := ops_sets M h a x hx
  obtain ⟨ys, yr⟩ := ops_sets M h b y hy
  simp only [Ev.free, Bool.and_eq_true, List.all_eq_true] at f
  refine ⟨?_, ?_⟩
  · intro t ht
    have := f.1 t (xs t ht)
    simp at this
    exact ⟨fun hz => this.2 (yr t hz), fun hb => this.1 (ys t hb)⟩
  · intro t ht hz
    have := f.2 t (ys t ht)
    simp at this
    exact this (xr t hz)

/-! ## Where things are: the two units of a pair, the home of a qubit -/

structure Places where
  home : Nat → Nat            -- the unit a data qubit lives in
  src : Nat → Nat             -- the unit that shares through pair `e`
  dst : Nat → Nat             -- the unit that receives

def Places.of (P : Places) : Wire → Nat
  | .q i => P.home i
  | .a e => P.src e
  | .b e => P.dst e

/-- The units an event happens at.  A heralded pair reaches both of its units; everything else,
readouts and corrections included, is one unit's own. -/
def Ev.units : Ev → List Nat
  | .gate u .. => [u]
  | .fail _ u v | .pair _ u v => [u, v]
  | .sign _ u | .copy _ _ u | .readA _ u | .fixZ _ _ u => [u]
  | .flip _ v | .fixX _ v | .turn _ v | .readB _ v => [v]

/-- Every ion an event touches is in a unit the event happens at. -/
def Ev.isLocal (P : Places) (e : Ev) : Bool :=
  (e.sets ++ e.reads).all fun w => decide (P.of w ∈ e.units)

theorem apart (P : Places) (M : Model R) (h : Hist) (a b : Ev) (la : a.isLocal P = true)
    (lb : b.isLocal P = true) (far : ∀ u ∈ a.units, u ∉ b.units) (φ : (Wire → Bool) → R) :
    a.act M h (b.act M h φ) = b.act M h (a.act M h φ) := by
  apply events_commute
  simp only [Ev.isLocal, List.all_eq_true, decide_eq_true_eq] at la lb
  simp only [Ev.free, Bool.and_eq_true, List.all_eq_true, Bool.not_eq_true', List.contains_eq_mem,
    decide_eq_false_iff_not]
  refine ⟨fun w hw => ⟨fun hb => ?_, fun hb => ?_⟩, fun w hw ha => ?_⟩
  · exact far _ (la w (List.mem_append_left _ hw)) (lb w (List.mem_append_left _ hb))
  · exact far _ (la w (List.mem_append_left _ hw)) (lb w (List.mem_append_right _ hb))
  · exact far _ (la w (List.mem_append_right _ ha)) (lb w (List.mem_append_left _ hw))

/-- **No races.**  Split the lowered circuit into one program per unit.  Let the units run them on
their own clocks, with factories that need any number of attempts.  Every such run leaves the
data in the state the source circuit prescribes, whatever was heralded and read. -/
theorem units_correct (P : Places) (M : Model R) (h : Hist) (p : List Stmt)
    (wf : openAfter [] p = some []) (l : List Ev) (ran : ∀ e ∈ l, e.isLocal P = true)
    (here : ∀ e ∈ lower p, e.isLocal P = true)
    (own : ∀ u, at' Ev.units u l = at' Ev.units u (lower p)) (ψ : (Nat → Bool) → R) :
    runEv M h l (holds [] ψ) = fun x => weight M p * holds [] (runGates M (erase p) ψ) x := by
  rw [← lower_correct M h p [] [] ψ wf]
  exact every_schedule (Ev.act M h) (fun e => e.isLocal P = true) Ev.units
    (fun a b la lb far s => apart P M h a b la lb far s)
    (fun a _ => by cases a <;> simp [Ev.units]) (lower p) l here ran own _

/-! ## A CNOT through a unit in between

Two units without a link of their own: `cx a c` is four gates through a qubit `b` of a third,
which gets its state back. -/

def through (g : Gate) (b : Nat) : List Gate :=
  match g with
  | ⟨"cx", [a], some c⟩ =>
    if a ≠ b ∧ b ≠ c ∧ a ≠ c then
      [⟨"cx", [a], some b⟩, ⟨"cx", [b], some c⟩, ⟨"cx", [a], some b⟩, ⟨"cx", [b], some c⟩]
    else [g]
  | _ => [g]

def expand : List (Gate × Option Nat) → List Gate
  | [] => []
  | (g, none) :: l => g :: expand l
  | (g, some b) :: l => through g b ++ expand l

theorem through_same (M : Model R) (g : Gate) (b : Nat) (ψ : (Nat → Bool) → R) :
    runGates M (through g b) ψ = (g.op M).act ψ := by
  unfold through
  split
  · rename_i a c
    split
    · rename_i d
      obtain ⟨ab, bc, ac⟩ := d
      have cb := Ne.symm bc
      have uu : ∀ (x : Nat → Bool) t u v, upd (upd x t u) t v = upd x t v := by
        intro x t u v; funext w; unfold upd; grind
      have cbx : ∀ (x : Nat → Bool) u v, upd (upd x c u) b v = upd (upd x b v) c u := fun x u v => upd_comm x cb u v
      have back : ∀ (x : Nat → Bool), upd x b (x b) = x := by intro x; funext w; unfold upd; grind
      funext x
      cases ha : x a <;> cases hb : x b <;> cases hc : x c <;>
        (have k := back x; rw [hb] at k
         simp [runGates, run, Gate.op, Op.act, M.cx, upd, ha, hb, hc, ab, bc, ac, cb]
         simp only [uu, cbx, k]
         try grind)
    · rfl
  · rfl

theorem expand_same (M : Model R) (l : List (Gate × Option Nat)) (ψ : (Nat → Bool) → R) :
    runGates M (expand l) ψ = runGates M (l.map Prod.fst) ψ := by
  induction l generalizing ψ with
  | nil => rfl
  | cons p l ih =>
    obtain ⟨g, v⟩ := p
    cases v with
    | none => exact ih _
    | some b =>
      show run _ (through g b ++ expand l) ψ = _
      rw [run_append]
      show runGates M (expand l) (runGates M (through g b) ψ) = _
      rw [through_same, ih]; rfl

/-! ## The verdict -/

def Ev.isFail : Ev → Bool | .fail .. => true | _ => false

/-- What a run knows at each moment.  A readout is used only after it is taken (`true` stands
for the receiver's), and a pair is tried for only until it is heralded. -/
def causal : List (Nat × Bool) → List Nat → List Ev → Bool
  | _, _, [] => true
  | read, made, .readA e _ :: l => causal ((e, false) :: read) made l
  | read, made, .readB e _ :: l => causal ((e, true) :: read) made l
  | read, made, .fixX e _ :: l => read.contains (e, false) && causal read made l
  | read, made, .fixZ _ e _ :: l => read.contains (e, true) && causal read made l
  | read, made, .fail e _ _ :: l => !made.contains e && causal read made l
  | read, made, .pair e _ _ :: l => causal read (e :: made) l
  | read, made, _ :: l => causal read made l

theorem quiet (M : Model R) (h : Hist) (l : List Ev) (φ : (Wire → Bool) → R) :
    runEv M h (l.filter fun e => !e.isFail) φ = runEv M h l φ := by
  induction l generalizing φ with
  | nil => rfl
  | cons e l ih => cases e <;> simp [Ev.isFail] <;> exact ih _

structure Case where
  source : List (Gate × Option Nat)     -- a gate, and the qubit it is relayed through, if any
  circuit : List Stmt
  ran : List Ev
  places : Places

def accept (c : Case) : Bool :=
  openAfter [] c.circuit == some [] &&
  (lower c.circuit).all (Ev.isLocal c.places) &&
  reorders Gate.free (erase c.circuit) (expand c.source) &&
  reorders Ev.free (c.ran.filter fun e => !e.isFail) (lower c.circuit) &&
  causal [] [] c.ran

/-- **What `accept` means.**  For every reading of the gates' names, every history and every
state of the data (entangled with anything outside the machine), the run the hardware performed
does what the source circuit does and leaves every communication ion clean. -/
theorem accept_sound (c : Case) (ok : accept c = true) (M : Model R) (h : Hist)
    (ψ : (Nat → Bool) → R) :
    runEv M h c.ran (holds [] ψ) =
      fun x => weight M c.circuit * holds [] (runGates M (c.source.map Prod.fst) ψ) x := by
  simp only [accept, Bool.and_eq_true, beq_iff_eq] at ok
  obtain ⟨⟨⟨⟨wf, _⟩, src⟩, ran⟩, _⟩ := ok
  have t := reorders_sound (Ev.act M h) Ev.free (fun a b f s => events_commute M h a b f s)
    _ (lower c.circuit) (holds [] ψ) ran
  have g := reorders_sound (fun (g : Gate) => (g.op M).act) Gate.free
    (fun a b f s => gates_commute M a b f s) (erase c.circuit) (expand c.source) ψ src
  rw [← quiet]
  show run (Ev.act M h) _ _ = _
  rw [t, ← runEv, lower_correct M h c.circuit [] [] ψ wf]
  have : runGates M (erase c.circuit) ψ = runGates M (c.source.map Prod.fst) ψ := by
    rw [← expand_same]; exact g
  rw [this]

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

/-! ## Reading a case -/

private def num (s : String) : Except String Nat :=
  match s.toNat? with | some n => .ok n | none => .error s!"expected a number, found {s}"
private def opt (s : String) : Except String (Option Nat) :=
  if s == "-" then .ok none else (num s).map some
private def ref (s : String) : Except String Ref := do
  match s.splitOn "@" with
  | [i] => return .data (← num i)
  | [i, e] => return .copy (← num e) (← num i)
  | _ => throw s!"expected an operand, found {s}"

structure Reading where
  case_ : Case := ⟨[], [], [], ⟨fun _ => 0, fun _ => 0, fun _ => 0⟩⟩
  home : Array (Nat × Nat) := #[]
  ends : Array (Nat × Nat × Nat) := #[]
  source : Array (Gate × Option Nat) := #[]
  circuit : Array Stmt := #[]
  ran : Array Ev := #[]

private def event : List String → Except String Ev
  | "gate" :: u :: n :: t :: zs => do return .gate (← num u) n (← zs.mapM ref) (← opt t)
  | ["fail", e, u, v] => do return .fail (← num e) (← num u) (← num v)
  | ["pair", e, u, v] => do return .pair (← num e) (← num u) (← num v)
  | ["sign", e, u] => do return .sign (← num e) (← num u)
  | ["copy", c, e, u] => do return .copy (← ref c) (← num e) (← num u)
  | ["readA", e, u] => do return .readA (← num e) (← num u)
  | ["flip", e, v] => do return .flip (← num e) (← num v)
  | ["fixX", e, v] => do return .fixX (← num e) (← num v)
  | ["turn", e, v] => do return .turn (← num e) (← num v)
  | ["readB", e, v] => do return .readB (← num e) (← num v)
  | ["fixZ", c, e, u] => do return .fixZ (← num c) (← num e) (← num u)
  | l => throw s!"not an event: {" ".intercalate l}"

private def line (r : Reading) (s : String) : Except String Reading := do
  match (s.trimAscii.toString.splitOn " ").filter (· ≠ "") with
  | [] => return r
  | ["home", q, u] => return {r with home := r.home.push (← num q, ← num u)}
  | ["ends", e, u, v] => return {r with ends := r.ends.push (← num e, ← num u, ← num v)}
  | "source" :: n :: via :: t :: zs =>
    return {r with source := r.source.push (⟨n, ← zs.mapM num, ← opt t⟩, ← opt via)}
  | "circuit" :: "gate" :: u :: n :: t :: zs =>
    return {r with circuit := r.circuit.push (.gate (← num u) n (← zs.mapM ref) (← opt t))}
  | ["circuit", "share", c, e, u, v] =>
    return {r with circuit := r.circuit.push (.share (← ref c) (← num e) (← num u) (← num v))}
  | ["circuit", "close", c, e, u, v] =>
    return {r with circuit := r.circuit.push (.close (← num c) (← num e) (← num u) (← num v))}
  | "ran" :: e => return {r with ran := r.ran.push (← event e)}
  | _ => throw s!"not understood: {s}"

def read (text : String) : Except String Case := do
  let r ← (text.splitOn "\n").foldlM line {}
  let home := r.home.toList
  let ends := r.ends.toList
  return ⟨r.source.toList, r.circuit.toList, r.ran.toList,
    ⟨fun q => (home.lookup q).getD 0, fun e => ((ends.lookup e).map Prod.fst).getD 0,
     fun e => ((ends.lookup e).map Prod.snd).getD 0⟩⟩

/-- Which of `accept`'s conditions hold, in its order. -/
def parts (c : Case) : List (String × Bool) :=
  [("every copy is opened, read only while open, and erased", openAfter [] c.circuit == some []),
   ("every event touches only ions of its own unit", (lower c.circuit).all (Ev.isLocal c.places)),
   ("the distributed circuit is the source circuit", reorders Gate.free (erase c.circuit) (expand c.source)),
   ("the hardware ran the distributed circuit", 
      reorders Ev.free (c.ran.filter fun e => !e.isFail) (lower c.circuit)),
   ("no readout is used before it is taken, and no pair is tried for after its herald", causal [] [] c.ran)]

theorem parts_accept (c : Case) : accept c = (parts c).all Prod.snd := by
  simp [accept, parts, Bool.and_assoc]

end QCCD.Distributed.IR
