import Lower
/-! # The lowering is right, for every history and every schedule -/
namespace QCCD.Distributed.IR
open Lean.Grind
variable {R : Type} [CommRing R]

theorem runEv_append (M : Model R) (h : Hist) (l r : List Ev) (φ : (Wire → Bool) → R) :
    runEv M h (l ++ r) φ = runEv M h r (runEv M h l φ) := run_append _ l r φ

theorem fits_a (A : List (Nat × Nat)) (x : Wire → Bool) (f : Fits A x) (e : Nat) : x (.a e) = false := (f e).1

/-- With pair `e` added to the open copies: its receiving half repeats `c`, the rest fits as before. -/
theorem fits_share (A : List (Nat × Nat)) (e c : Nat) (x : Wire → Bool) (new : A.lookup e = none) :
    Fits ((e, c) :: A) x ↔ (x (.a e) = false ∧ x (.b e) = x (.q c)) ∧
      Fits A (upd (upd x (.a e) false) (.b e) false) := by
  constructor
  · intro f
    refine ⟨⟨(f e).1, by simpa [carried, List.lookup] using (f e).2⟩, ?_⟩
    intro e'
    have g := f e'
    by_cases h : e' = e
    · subst h; simp [carried, new]
    · have h' : (e' == e) = false := by simpa using h
      simp [carried, List.lookup, h'] at g
      simp [carried, h]; exact g
  · rintro ⟨⟨ha, hb⟩, f⟩ e'
    by_cases h : e' = e
    · subst h; simp [carried, List.lookup, ha, hb]
    · have h' : (e' == e) = false := by simpa using h
      have g := f e'
      simp [carried, h] at g
      simp [carried, List.lookup, h']; exact g

/-- Where the open copies fit, a live reference has its qubit's value. -/
theorem live_reads (A : List (Nat × Nat)) (x : Wire → Bool) (c : Ref) (ok : live A c = true)
    (f : Fits A x) : x c.wire = x (.q c.qubit) := by
  cases c with
  | data i => rfl
  | copy e i => simp only [live, decide_eq_true_eq] at ok; simp [Ref.wire, Ref.qubit, (f e).2, carried, ok]

theorem holds_share (M : Model R) (h : Hist) (A : List (Nat × Nat)) (c : Ref) (e u v : Nat)
    (ψ : (Nat → Bool) → R) (new : A.lookup e = none) (ok : live A c = true) :
    runEv M h [.pair e u v, .sign e u, .copy c e u, .readA e u, .flip e v, .fixX e v] (holds A ψ) =
      fun x => M.r * holds ((e, c.qubit) :: A) ψ x := by
  have na : c.wire ≠ .a e := by cases c <;> simp [Ref.wire]
  have nb : c.wire ≠ .b e := by
    cases c with
    | data i => simp [Ref.wire]
    | copy e' i => intro eq; simp only [Ref.wire, Wire.b.injEq] at eq; subst eq; simp [live, new] at ok
  funext x
  rw [share_acts M h c e u v _ x nb]
  unfold holds
  by_cases f : Fits A (upd (upd x (.a e) false) (.b e) false)
  · have same : x c.wire = x (.q c.qubit) := by simpa [na, nb] using live_reads A _ c ok f
    rw [same]
    by_cases near : x (.a e) = false ∧ x (.b e) = x (.q c.qubit)
    · simp [near, f, (fits_share A e c.qubit x new).mpr ⟨near, f⟩]
    · have : ¬ Fits ((e, c.qubit) :: A) x := fun g => near ((fits_share A e c.qubit x new).mp g).1
      simp [near, this]; grind
  · have : ¬ Fits ((e, c.qubit) :: A) x := fun g => f ((fits_share A e c.qubit x new).mp g).2
    simp [f, this]; grind

theorem lookup_filter (A : List (Nat × Nat)) (e e' : Nat) (ne : e' ≠ e) :
    (A.filter (fun x => x.1 != e)).lookup e' = A.lookup e' := by
  induction A with
  | nil => rfl
  | cons p A ih =>
    obtain ⟨k, c⟩ := p
    by_cases h : k = e
    · subst h
      have : (e' == k) = false := by simpa using ne
      simp [List.lookup, this, ih]
    · have : (k != e) = true := by simpa using h
      rw [List.filter_cons_of_pos (by simpa using h)]
      simp only [List.lookup, ih]

/-- Setting the receiving half of `e` to `v` fits the open copies exactly when the state without
`e` fits and `v` repeats the qubit. -/
theorem fits_close (A : List (Nat × Nat)) (e c : Nat) (x : Wire → Bool) (v : Bool)
    (there : A.lookup e = some c) (gone : (A.filter (fun x => x.1 != e)).lookup e = none)
    (hb : x (.b e) = false) :
    Fits A (upd x (.b e) v) ↔ v = x (.q c) ∧ Fits (A.filter (fun x => x.1 != e)) x := by
  constructor
  · intro f
    refine ⟨by simpa [carried, there] using (f e).2, ?_⟩
    intro e'
    have g := f e'
    by_cases h : e' = e
    · subst h; simp at g; simp [carried, gone, hb, g.1]
    · simp [carried, h] at g; simp only [carried]; rw [lookup_filter A e e' h]; exact g
  · rintro ⟨hv, f⟩ e'
    have g := f e'
    by_cases h : e' = e
    · subst h; simp [carried, there, hv, g.1]
    · simp only [carried] at g; rw [lookup_filter A e e' h] at g; simp [carried, h]; exact g

theorem holds_close (M : Model R) (h : Hist) (A : List (Nat × Nat)) (c e u v : Nat)
    (ψ : (Nat → Bool) → R) (there : A.lookup e = some c)
    (gone : (A.filter (fun x => x.1 != e)).lookup e = none) :
    runEv M h [.turn e v, .readB e v, .fixZ c e u] (holds A ψ) =
      fun x => M.r * holds (A.filter (fun x => x.1 != e)) ψ x := by
  funext x
  rw [close_acts]
  by_cases hb : x (.b e) = false
  · have t := fits_close A e c x true there gone hb
    have f := fits_close A e c x false there gone hb
    unfold holds
    by_cases g : Fits (A.filter (fun x => x.1 != e)) x
    · cases hc : x (.q c) <;> cases hk : h.k e <;> simp [hb, hc, g, t, f, neg] <;> grind
    · simp [hb, g, t, f]; grind
  · have : ¬ Fits (A.filter (fun x => x.1 != e)) x := by
      intro g; have := (g e).2; simp only [carried] at this; rw [gone] at this; exact hb this
    simp [holds, hb, this]; grind

theorem holds_gate (M : Model R) (h : Hist) (A : List (Nat × Nat)) (u : Nat) (n : String)
    (zs : List Ref) (t : Option Nat) (ψ : (Nat → Bool) → R)
    (reads : ∀ z ∈ zs, live A z = true)
    (alone : ∀ q, t = some q → ∀ p ∈ A, p.2 ≠ q) :
    runEv M h [.gate u n zs t] (holds A ψ) =
      holds A ((Gate.op M ⟨n, zs.map Ref.qubit, t⟩).act ψ) := by
  funext x
  have vals : Fits A x → (zs.map Ref.wire).map x = (zs.map Ref.qubit).map (fun i => x (.q i)) := by
    intro f
    simp only [List.map_map]
    apply List.map_congr_left
    intro z hz
    exact live_reads A x z (reads z hz) f
  cases t with
  | none =>
    by_cases f : Fits A x
    · simp [runEv, run, Ev.act, Ev.ops, Op.act, Gate.op, holds, f, vals f]
    · simp [runEv, run, Ev.act, Ev.ops, Op.act, holds, f]; grind
  | some q =>
    have keep : ∀ v, Fits A (upd x (.q q) v) ↔ Fits A x := by
      intro v
      have same : ∀ e, carried A (upd x (.q q) v) e = carried A x e := by
        intro e
        unfold carried
        cases hl : A.lookup e with
        | none => rfl
        | some c =>
          have mem : (e, c) ∈ A := by
            clear reads alone vals
            induction A with
            | nil => simp at hl
            | cons p A ih =>
              obtain ⟨k, d⟩ := p
              simp only [List.lookup] at hl
              split at hl
              · rename_i he; simp at he hl; simp [he, hl]
              · exact List.mem_cons_of_mem _ (ih hl)
          have := alone q rfl _ mem
          simp at this; simp [this]
      constructor
      · intro f e
        have g := f e
        rw [same] at g
        simpa using g
      · intro f e
        have g := f e
        rw [same]
        simpa using g
    have low : (fun i => !decide (i = q) && x (.q i)) = upd (fun i => x (.q i)) q false := by
      funext i; unfold upd; by_cases h : i = q <;> simp [h]
    have high : (fun i => decide (i = q) || x (.q i)) = upd (fun i => x (.q i)) q true := by
      funext i; unfold upd; by_cases h : i = q <;> simp [h]
    by_cases f : Fits A x
    · have := vals f
      simp only [List.map_map] at this
      simp [runEv, run, Ev.act, Ev.ops, Op.act, Gate.op, holds, f, keep, this, low, high]
    · simp [runEv, run, Ev.act, Ev.ops, Op.act, holds, f, keep]; grind

/-- One factor for each pair made and each copy erased. -/
def weight (M : Model R) : List Stmt → R
  | [] => 1
  | .gate .. :: p => weight M p
  | _ :: p => M.r * weight M p

theorem runEv_scale (M : Model R) (h : Hist) (l : List Ev) (k : R) (φ : (Wire → Bool) → R) :
    runEv M h l (fun x => k * φ x) = fun x => k * runEv M h l φ x := by
  have ops : ∀ (os : List (Op Wire R)) (φ : (Wire → Bool) → R),
      run Op.act os (fun x => k * φ x) = fun x => k * run Op.act os φ x := by
    intro os
    induction os with
    | nil => intro φ; rfl
    | cons o os ih => intro φ; rw [run_cons, act_scale, ih, run_cons]
  induction l generalizing φ with
  | nil => rfl
  | cons e l ih =>
    show runEv M h l (Ev.act M h e _) = fun x => k * runEv M h l (Ev.act M h e φ) x
    rw [← ih]; congr 1; exact ops _ φ

/-- **The lowering is right.**  Whatever the heralds said and the detectors read, the events of
a well-formed distributed circuit take a machine that holds `ψ` to one that holds the circuit's
result on `ψ`, with a weight that depends on neither. -/
theorem lower_correct (M : Model R) (h : Hist) (p : List Stmt) (A B : List (Nat × Nat))
    (ψ : (Nat → Bool) → R) (wf : openAfter A p = some B) :
    runEv M h (lower p) (holds A ψ) = fun x => weight M p * holds B (runGates M (erase p) ψ) x := by
  induction p generalizing A ψ with
  | nil => simp [openAfter] at wf; subst wf; funext x; simp [lower, runEv, erase, runGates, weight]; grind
  | cons s p ih =>
    cases s with
    | gate u n zs t =>
      simp only [openAfter] at wf
      split at wf
      · rename_i ok
        simp only [Bool.and_eq_true, List.all_eq_true] at ok
        obtain ⟨⟨reads, alone⟩, _⟩ := ok
        have one := holds_gate M h A u n zs t ψ
          reads
          (fun q eq pr hp => by subst eq; simp at alone; exact alone _ _ hp)
        show runEv M h ([.gate u n zs t] ++ lower p) _ = _
        rw [runEv_append, one, ih A _ wf]; rfl
      · simp at wf
    | share c e u v =>
      simp only [openAfter] at wf
      split at wf
      · rename_i new
        show runEv M h ([.pair e u v, .sign e u, .copy c e u, .readA e u, .flip e v, .fixX e v] ++ lower p) _ = _
        rw [runEv_append, holds_share M h A c e u v ψ new.1 new.2, runEv_scale, ih _ _ wf]
        funext x; simp only [weight, erase]; grind
      · simp at wf
    | close c e u v =>
      simp only [openAfter] at wf
      split at wf
      · rename_i ok
        show runEv M h ([.turn e v, .readB e v, .fixZ c e u] ++ lower p) _ = _
        rw [runEv_append, holds_close M h A c e u v ψ ok.1 ok.2, runEv_scale, ih _ _ wf]
        funext x; simp only [weight, erase]; grind
      · simp at wf
end QCCD.Distributed.IR
