import Correct
/-! # What may change places, and where things are

`events_commute`  two events that share only ions they both leave alone commute
`expand_same`     a CNOT may go through a qubit of a unit in between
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

end QCCD.Distributed.IR
